"""Check the merged project graph against the Clang oracle (docs/specs/c-property-graph-spec.md §7, §12.7).

    python tools/conformance/check_c_project.py [--corpus zlib --corpus lua] [--jobs 3] [--show 30]

For each corpus the project is built from the .c files with ``build_project`` (the same -I/-D as the
manifest, plus the GCC version override of fetch_c_corpus.CPP_FLAGS, so that the preprocessed text is
the one the oracle saw).  Then, per corpus:

  (a) clang: every file's oracle JSON (functions with ``storage`` and their direct calls) gives the
      cross-file direct-call edges (caller file, caller, callee's defining file, callee, count); a callee
      is resolved like the linker: a static function of the caller's file first, then the external
      definition of that name in the project; a callee without a definition in the project (libc,
      builtins, functions defined in headers) is counted as "external".
  (b) Orion: the same edges from the merged graph's call layer (Call → Func definition and its file).
  (c) The cross-file edges must be identical (multiset); same-file calls and external callees are
      compared too.  Every difference is printed.  Exit code 0 only if everything matches.
  (d) Also shown: same-file calls, static functions, static names defined in several files.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))

ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))


def _fetch_module():
    spec = importlib.util.spec_from_file_location("fetch_c_corpus", HERE / "fetch_c_corpus.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gcc_override_defines(cpp_flags):
    """The -D options of fetch_c_corpus.CPP_FLAGS (the GCC version the oracle's .i were made with)."""
    return [flag[2:] for flag in cpp_flags if flag.startswith("-D")]


def rel_of(corpus, file):
    return os.path.relpath(file, corpus["root"]).replace("\\", "/")


# -- (a) clang ------------------------------------------------------------------------
def edges_from_oracle(name, corpus):
    functions = {}       # rel -> [function records]
    for file in corpus["files"]:
        rel = rel_of(corpus, file)
        path = ROOT / "oracle" / name / (rel[:-2] + ".json")
        oracle = json.loads(path.read_text(encoding="utf-8"))
        functions[rel] = oracle["functions"] if oracle["accepted"] else []
    statics = {(rel, f["name"]) for rel, fs in functions.items() for f in fs if f.get("storage") == "static"}
    external = defaultdict(list)
    for rel, fs in functions.items():
        for f in fs:
            if f.get("storage") != "static":
                external[f["name"]].append(rel)
    cross, same, outside = Counter(), Counter(), Counter()
    for rel, fs in functions.items():
        for f in fs:
            for callee in f["calls"]:
                if (rel, callee) in statics:
                    target = rel
                elif external.get(callee):
                    target = external[callee][0]
                else:
                    outside[callee] += 1
                    continue
                if target == rel:
                    same[(rel, f["name"], callee)] += 1
                else:
                    cross[(rel, f["name"], target, callee)] += 1
    duplicates = {n: files for n, files in external.items() if len(files) > 1}
    return {"cross": cross, "same": same, "outside": outside, "statics": statics, "external_defs": duplicates,
            "functions": sum(len(fs) for fs in functions.values())}


# -- (b) Orion ------------------------------------------------------------------------
def edges_from_graph(g, project_files):
    from orionparser.graph import model as M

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
        else:
            external[data["name"]].append(data["file"])
        seen, stack = set(), [func]
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            for _, child, edge in g.out_edges(node, data=True):
                if edge["layer"] == M.AST:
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
    return {"cross": cross, "same": same, "outside": outside, "statics": statics, "external_defs": duplicates,
            "functions": functions}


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", action="append", help="default: zlib and lua")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--show", type=int, default=30)
    parser.add_argument("--cache", action="store_true", help="use the graph cache (default: build afresh)")
    args = parser.parse_args(argv)

    from orionparser.graph.c_builder import validate_graph
    from orionparser.graph.project import build_project, failed_units

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    cpp_flags = manifest.get("cpp_flags") or _fetch_module().CPP_FLAGS
    override = gcc_override_defines(cpp_flags)
    total = 0
    for name in args.corpus or ["zlib", "lua"]:
        corpus = manifest["corpora"][name]
        defines = override + list(corpus["defines"])
        started = time.time()
        g = build_project(corpus["files"], include_dirs=corpus["include_dirs"], defines=defines,
                          root=corpus["root"], jobs=args.jobs, use_cache=args.cache,
                          undefines=[d.split("=", 1)[0] for d in override])
        seconds = time.time() - started
        failures = failed_units(g)
        project_files = {rel_of(corpus, f) for f in corpus["files"]}
        clang = edges_from_oracle(name, corpus)
        orion = edges_from_graph(g, project_files)
        problems = validate_graph(g)
        print(f"== {name}: {len(corpus['files'])} files  (-I {len(corpus['include_dirs'])} dirs, "
              f"-D {' -D'.join(defines)})")
        print(f"   project graph: {g.number_of_nodes()} nodes, {g.number_of_edges()} edges, {seconds:.1f}s, "
              f"failed units {len(failures)}, validate_graph problems {len(problems)}, "
              f"warnings {len(g.graph.get('warnings', []))}")
        for unit in failures:
            print(f"   FAIL {unit['file']}: {unit['error'][:200]}")
        for warning in g.graph.get("warnings", []):
            print(f"   warning: {warning['message']}")
        rows = [("functions defined", clang["functions"], orion["functions"]),
                ("cross-file direct calls (edges)", len(clang["cross"]), len(orion["cross"])),
                ("cross-file direct calls (count)", sum(clang["cross"].values()), sum(orion["cross"].values())),
                ("same-file direct calls (count)", sum(clang["same"].values()), sum(orion["same"].values())),
                ("calls to callees outside the project", sum(clang["outside"].values()),
                 sum(orion["outside"].values())),
                ("static functions", len(clang["statics"]), len(orion["statics"]))]
        print(f"   {'':<40} {'clang':>8} {'orion':>8}")
        for label, a, b in rows:
            print(f"   {label:<40} {a:>8} {b:>8}{'' if a == b else '   <-- differs'}")
        static_names = Counter(n for _, n in orion["statics"])
        shared = sorted(n for n, c in static_names.items() if c > 1)
        print(f"   static names defined in more than one file: {len(shared)}"
              + (f" — {', '.join(f'{n} ({c} files)' for n, c in ((n, static_names[n]) for n in shared))}"
                 if shared else ""))
        if orion["external_defs"] or clang["external_defs"]:
            print(f"   external names defined in more than one file: clang {clang['external_defs']} / "
                  f"orion {orion['external_defs']}")
        differences = diff("cross", clang["cross"], orion["cross"], args.show)
        differences += diff("same", clang["same"], orion["same"], args.show)
        differences += diff("outside", clang["outside"], orion["outside"], args.show)
        differences += int(clang["statics"] != orion["statics"])
        differences += len(failures) + len(problems)
        print(f"   result: {'MATCH' if differences == 0 else f'{differences} differences'}")
        total += differences
    print(f"\nGCC version override used for the project build (as in the oracle's .i, which fetch_c_corpus made "
          f"with {' '.join(f for f in cpp_flags if f.startswith('-D'))}): "
          f"{' '.join('-U' + d.split('=', 1)[0] + ' -D' + d for d in override)}")
    print(f"total differences: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
