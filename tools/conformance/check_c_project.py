"""Check the merged project graph against the Clang oracle (docs/specs/c-property-graph-spec.md §7, §12.7).

    python tools/conformance/check_c_project.py [--corpus zlib --corpus lua] [--jobs 3] [--show 30]
    python tools/conformance/check_c_project.py --cases     # the small projects of tests/conformance/c_projects/

For each project the graph is built from the .c files with ``build_project`` (corpus: the same -I/-D as
the manifest plus the GCC version override of fetch_c_corpus.CPP_FLAGS, so that the preprocessed text is
the one the oracle saw; cases: each unit's own flags, compile_commands.json included).  Then:

  (a) clang: the oracle's functions of every unit (``calls``, ``linkage``, ``inline_definition``,
      ``weak``) give the direct-call edges (caller file, caller, callee's defining file, callee, count).
      A callee is resolved like the linker (one rule shared with project.merge_graphs, spec §7):
        1. an internal-linkage (``static`` on any declaration) definition in the caller's unit;
        2. an inline definition in the caller's unit, unless the project has an external definition;
        3. the strong external definitions: the caller's own unit if it has one, else the first;
        4. else the weak ones: the first;
        5. otherwise "outside" (libc, builtins, functions defined in headers).
      Expected warnings: an ODR "warn" per name with strong definitions at more than one place, an
      "info" per name with only weak definitions at more than one place.
  (b) Orion: the same edges from the merged graph's call layer, and its ODR / weak warnings.
  (c) Everything must be identical; every difference is printed.  Exit code 0 only if all match.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
CASES = HERE.parents[1] / "tests" / "conformance" / "c_projects"
OVERRIDE = ["__GNUC__=4", "__GNUC_MINOR__=2", "__GNUC_PATCHLEVEL__=1"]
AUDIT_ROOT = "C:/tmp/orion-audit3/proj/"     # absolute paths the copied compile_commands.json files mention


def _fetch_module():
    spec = importlib.util.spec_from_file_location("fetch_c_corpus", HERE / "fetch_c_corpus.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gcc_override_defines(cpp_flags):
    """The -D options of fetch_c_corpus.CPP_FLAGS (the GCC version the oracle's .i were made with)."""
    return [flag[2:] for flag in cpp_flags if flag.startswith("-D")]


def rel_of(root, file):
    return os.path.relpath(file, root).replace("\\", "/")


# -- (a) clang ------------------------------------------------------------------------
def linker(functions):
    """``functions``: {unit: [records with name, linkage / storage, inline_definition, weak]} → (resolve(unit,
    callee) → the unit whose definition a call reaches, or None for one outside the project; internal, strong,
    weak): the linker's rule of spec §7, the one project.merge_graphs follows (check_c_calls uses it too)."""
    internal = {(rel, f["name"]) for rel, fs in functions.items() for f in fs if f.get("linkage") == "internal"
                or (f.get("linkage") is None and f.get("storage") == "static")}
    inline = {(rel, f["name"]) for rel, fs in functions.items() for f in fs if f.get("inline_definition")}
    strong, weak = defaultdict(list), defaultdict(list)
    for rel, fs in functions.items():
        for f in fs:
            if (rel, f["name"]) in internal or (rel, f["name"]) in inline:
                continue
            (weak if f.get("weak") else strong)[f["name"]].append(rel)

    def resolve(rel, callee):
        if (rel, callee) in internal:
            return rel
        if (rel, callee) in inline and not strong.get(callee) and not weak.get(callee):
            return rel
        if strong.get(callee):
            return rel if rel in strong[callee] else strong[callee][0]
        if weak.get(callee):
            return weak[callee][0]
        return None

    return resolve, internal, strong, weak


def edges_from_oracle(functions):
    """``functions``: {unit file (relative): [oracle function records]} → edges and expected warnings."""
    resolve, internal, strong, weak = linker(functions)
    cross, same, outside = Counter(), Counter(), Counter()
    for rel, fs in functions.items():
        for f in fs:
            for callee in f["calls"]:
                target = resolve(rel, callee)
                if target is None:
                    outside[callee] += 1
                    continue
                if target == rel:
                    same[(rel, f["name"], callee)] += 1
                else:
                    cross[(rel, f["name"], target, callee)] += 1
    warnings = Counter()
    for name, places in strong.items():
        if len(set(places)) > 1:
            warnings["warn"] += 1
    for name, places in weak.items():
        if not strong.get(name) and len(set(places)) > 1:
            warnings["info"] += 1
    statics = {(rel, name) for rel, name in internal}
    duplicates = {n: files for n, files in strong.items() if len(files) > 1}
    return {"cross": cross, "same": same, "outside": outside, "statics": statics, "external_defs": duplicates,
            "functions": sum(len(fs) for fs in functions.values()), "warnings": warnings}


# -- (b) Orion ------------------------------------------------------------------------
def edges_from_graph(g, project_files):
    from orionparser.graph import model as M
    from orionparser.graph.walk import contains

    nodes = g.nodes
    cross, same, outside = Counter(), Counter(), Counter()
    statics, functions = set(), 0
    external = defaultdict(list)
    for func, data in nodes(data=True):
        if data["kind"] != M.FUNC or not data.get("is_definition") or data["file"] not in project_files:
            continue
        functions += 1
        if data.get("storage") == "static":
            statics.add((data["file"], data["name"]))
        elif not data.get("inline_definition") and not data.get("weak"):
            external[data["name"]].append(data["file"])
        seen, stack = set(), [func]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            for _, child, edge in g.out_edges(node, data=True):
                if contains(edge):
                    stack.append(child)
            if nodes[node]["kind"] != M.CALL or nodes[node]["resolved"] not in M.DIRECT_RESOLUTIONS:
                continue
            targets = [v for _, v, e in g.out_edges(node, data=True)
                       if e["layer"] == M.CALL_LAYER and e["certainty"] == M.CERTAIN]
            target = nodes[targets[0]] if targets else None
            if target is None or not target.get("is_definition") or target["file"] not in project_files:
                outside[nodes[node]["callee_name"]] += 1
            elif target["file"] == data["file"]:
                same[(data["file"], data["name"], target["name"])] += 1
            else:
                cross[(data["file"], data["name"], target["file"], target["name"])] += 1
    duplicates = {n: sorted(files) for n, files in external.items() if len(files) > 1}
    warnings = Counter(w["level"] for w in g.graph.get("warnings", ())
                       if "ODR" in w["message"] or "weak" in w["message"])
    return {"cross": cross, "same": same, "outside": outside, "statics": statics, "external_defs": duplicates,
            "functions": functions, "warnings": warnings}


def diff(label, expected, actual, show):
    lines = []
    for key in sorted(set(expected) | set(actual), key=str):
        if expected.get(key, 0) != actual.get(key, 0):
            lines.append(f"    {label} {key}: clang {expected.get(key, 0)} / orion {actual.get(key, 0)}")
    for line in lines[:show]:
        print(line)
    if len(lines) > show:
        print(f"    … {len(lines) - show} more")
    return len(lines)


def report(clang, orion, show, extra=0):
    rows = [("functions defined", clang["functions"], orion["functions"]),
            ("cross-file direct calls (edges)", len(clang["cross"]), len(orion["cross"])),
            ("cross-file direct calls (count)", sum(clang["cross"].values()), sum(orion["cross"].values())),
            ("same-file direct calls (count)", sum(clang["same"].values()), sum(orion["same"].values())),
            ("calls to callees outside the project", sum(clang["outside"].values()),
             sum(orion["outside"].values())),
            ("static functions", len(clang["statics"]), len(orion["statics"])),
            ("ODR warnings", clang["warnings"]["warn"], orion["warnings"]["warn"]),
            ("weak-only infos", clang["warnings"]["info"], orion["warnings"]["info"])]
    print(f"   {'':<40} {'clang':>8} {'orion':>8}")
    for label, a, b in rows:
        print(f"   {label:<40} {a:>8} {b:>8}{'' if a == b else '   <-- differs'}")
    differences = diff("cross", clang["cross"], orion["cross"], show)
    differences += diff("same", clang["same"], orion["same"], show)
    differences += diff("outside", clang["outside"], orion["outside"], show)
    differences += int(clang["functions"] != orion["functions"])
    differences += int(clang["statics"] != orion["statics"])
    differences += sum(clang["warnings"][k] != orion["warnings"][k] for k in ("warn", "info"))
    differences += extra
    print(f"   result: {'MATCH' if differences == 0 else f'{differences} differences'}")
    return differences


# -- corpus ---------------------------------------------------------------------------------
def check_corpus(name, corpus, override, args):
    from orionparser.graph.c_builder import validate_graph
    from orionparser.graph.project import build_project, failed_units

    defines = override + list(corpus["defines"])
    # a unit clang takes only in its lenient tier is analyzed with Orion's lenient option (spec §12.8); one option
    # for the project: lenient if any unit needs it (a unit the strict tier takes has nothing it changes)
    lenient = any(json.loads((ROOT / "oracle" / name / (rel_of(corpus["root"], file)[:-2] + ".json"))
                             .read_text(encoding="utf-8")).get("tier") == "lenient" for file in corpus["files"])
    started = time.time()
    g = build_project(corpus["files"], include_dirs=corpus["include_dirs"], defines=defines,
                      root=corpus["root"], jobs=args.jobs, use_cache=args.cache,
                      undefines=[d.split("=", 1)[0] for d in override], **({"lenient": True} if lenient else {}))
    seconds = time.time() - started
    failures = failed_units(g)
    functions = {}
    for file in corpus["files"]:
        rel = rel_of(corpus["root"], file)
        oracle = json.loads((ROOT / "oracle" / name / (rel[:-2] + ".json")).read_text(encoding="utf-8"))
        functions[rel] = oracle["functions"] if oracle["accepted"] else []
    clang = edges_from_oracle(functions)
    orion = edges_from_graph(g, set(functions))
    problems = validate_graph(g)
    print(f"== {name}: {len(corpus['files'])} files  (-I {len(corpus['include_dirs'])} dirs, "
          f"-D {' -D'.join(defines)})")
    print(f"   project graph: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges, {seconds:.1f}s, "
          f"failed units {len(failures)}, validate_graph problems {len(problems)}, "
          f"warnings {len(g.graph.get('warnings', []))}")
    for unit in failures:
        print(f"   FAIL {unit['file']}: {unit['error'][:200]}")
    for warning in g.graph.get("warnings", []):
        print(f"   {warning['level']}: {warning['message']}")
    static_names = Counter(n for _, n in orion["statics"])
    shared = sorted(n for n, c in static_names.items() if c > 1)
    print(f"   static names defined in more than one file: {len(shared)}"
          + (f" — {', '.join(f'{n} ({static_names[n]} files)' for n in shared)}" if shared else ""))
    if orion["external_defs"] or clang["external_defs"]:
        print(f"   external names defined in more than one file: clang {clang['external_defs']} / "
              f"orion {orion['external_defs']}")
    return report(clang, orion, args.show, len(failures) + len(problems))


# -- small projects ---------------------------------------------------------------------------
def copy_project(source, work):
    """A copy whose compile_commands files point at the copy (they were written for the auditor's folder)."""
    target = Path(work) / source.name
    shutil.copytree(source, target)
    for database in list(target.rglob("*.json")):
        text = database.read_text(encoding="utf-8")
        database.write_text(text.replace(AUDIT_ROOT + source.name, str(target).replace("\\", "/")),
                            encoding="utf-8")
    return target


def oracle_for_units(units, work):
    """Each unit preprocessed with its own options, then the tiered oracle: {path: functions or error}."""
    import c_clang_oracle as oracle
    from orionparser.languages.c.preprocess import select_preprocessor

    tool = select_preprocessor()
    results = {}
    for index, (path, options) in enumerate(units):
        try:
            text = tool.run(path, standard=options.get("standard") or "c17", dialect="c",
                            include_dirs=options.get("include_dirs", ()), defines=options.get("defines", ()),
                            system_include_dirs=options.get("system_include_dirs", ()),
                            undefines=options.get("undefines", ()), forced_includes=options.get("forced_includes", ()))
        except (ValueError, OSError) as error:
            results[str(path)] = {"error": "preprocess: " + str(error).splitlines()[0][:160]}
            continue
        # clang reads the built-in preprocessor's text, not the .c: it must be GNU cpp 11's view (audit8 A5)
        import c_gnu_pp_oracle as gnu_pp
        same, why = gnu_pp.text_is_gnu(
            text, path, list(options.get("include_dirs", ())),
            [("U", u) for u in options.get("undefines", ())] + [("D", d) for d in options.get("defines", ())],
            gnu_pp.gcc_args(options.get("system_include_dirs", ()), options.get("forced_includes", ()),
                            options.get("standard")))
        if not same:
            results[str(path)] = {"error": "not GNU cpp's view: " + why[:160], "not_gnu_view": True}
            continue
        ipath = Path(work) / f"unit{index}.i"
        ipath.write_text(text, encoding="utf-8", newline="\n")
        res = oracle.run_tiered(str(ipath), str(path))
        if not res["accepted"]:
            results[str(path)] = {"error": "clang: " + (res["diagnostics"] or [{"message": "rejected"}])[0]["message"]}
            continue
        results[str(path)] = {"functions": res["functions"], "tier": res["tier"]}
    return results


def check_case(source, show):
    from orionparser.graph.c_builder import validate_graph
    from orionparser.graph.project import build_project, collect_units, failed_units

    with tempfile.TemporaryDirectory() as work:
        project = copy_project(source, work)
        common = {"undefines": [d.split("=")[0] for d in OVERRIDE]}
        try:
            units, _, _ = collect_units(project, defines=OVERRIDE, **common)
        except ValueError as error:
            print(f"== {source.name}: {error}")
            return 1
        expected = oracle_for_units(units, work)
        # (Orion's lenient option, spec §12.8, if clang takes some unit only in its lenient tier)
        if any(result.get("tier") == "lenient" for result in expected.values()):
            common["lenient"] = True
        g = build_project(project, defines=OVERRIDE, use_cache=False, **common)
        failed = {os.path.normcase(u["file"]): u["error"] for u in failed_units(g)}
        functions = {}
        disagreements = 0
        lines = []
        for path, result in expected.items():
            rel = rel_of(project, path)
            orion_error = failed.get(os.path.normcase(path))
            if result.get("not_gnu_view"):
                disagreements += 1          # (no GNU view to compare with: fail loudly, audit8 A5)
                lines.append(f"   DIFF unit {rel}: {result['error'][:150]}")
                continue
            if "error" in result:
                lines.append(f"   unit {rel}: clang side {result['error'][:90]} / orion "
                             f"{'fails too' if orion_error else 'analyzes it'}")
                continue
            if orion_error:
                disagreements += 1
                lines.append(f"   DIFF unit {rel}: clang accepts ({result['tier']}), orion fails: {orion_error[:120]}")
                continue
            functions[rel] = result["functions"]
        print(f"== {source.name}: {len(units)} units, {len(functions)} compared, warnings "
              f"{[w['message'][:70] for w in g.graph.get('warnings', [])]}")
        for line in lines:
            print(line)
        problems = validate_graph(g)
        if problems:
            print(f"   validate_graph: {problems[:3]}")
        clang = edges_from_oracle(functions)
        orion = edges_from_graph(g, set(functions))
        return report(clang, orion, show, disagreements + len(problems))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: zlib and lua")
    parser.add_argument("--cases", action="store_true", help="check the projects of tests/conformance/c_projects")
    parser.add_argument("--project", action="append", help="with --cases: only these project folders")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--show", type=int, default=30)
    parser.add_argument("--cache", action="store_true", help="use the graph cache (default: build afresh)")
    args = parser.parse_args(argv)

    total = 0
    if args.cases:
        results = []
        for project in sorted(p for p in CASES.iterdir() if p.is_dir()):
            if args.project and project.name not in args.project:
                continue
            differences = check_case(project, args.show)
            results.append((project.name, differences))
            total += differences
        print("\nproject                      result")
        for name, differences in results:
            print(f"{name:28} {'MATCH' if differences == 0 else f'{differences} differences'}")
    else:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        cpp_flags = manifest.get("cpp_flags") or _fetch_module().CPP_FLAGS
        override = gcc_override_defines(cpp_flags)
        for name in args.corpus or ["zlib", "lua"]:
            total += check_corpus(name, manifest["corpora"][name], override, args)
        print(f"\nGCC version override used for the project build (as in the oracle's .i, which fetch_c_corpus made "
              f"with {' '.join(f for f in cpp_flags if f.startswith('-D'))}): "
              f"{' '.join('-U' + d.split('=', 1)[0] + ' -D' + d for d in override)}")
    print(f"total differences: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
