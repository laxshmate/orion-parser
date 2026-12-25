"""Check the caller / callee relations Orion *reports* against Clang (docs/specs/c-property-graph-spec.md §12.7).

    python tools/conformance/check_c_calls.py                 # every tests/conformance/c_cases/*.c and c_projects/*
    python tools/conformance/check_c_calls.py --corpus zlib --corpus lua --corpus c-testsuite
    python tools/conformance/check_c_calls.py --only bd1 --only p14 [--show 20] [--json out.json]

check_c_graph / check_c_cases / check_c_project read the *graph* with walks of their own, and check_c_lists
compares only the declarations of ``list``.  This one goes through the readers a user sees and compares what
they say with libclang's cursors of the same .c files (clang preprocesses them itself with the target profile):

  list      ``list --kind functions``: callers / callees of every function definition
            ``list --kind calls``: (line, col, caller, callee) of every call of a named function, and
            (line, col, caller) of every call through an expression; where the expression names one function for
            clang (``(*f)()``, ``_Generic``, ``__builtin_choose_expr``, a comma) it must be among the candidates
  analyze   the call_tree of one file (``_c_summary``) or of a project (``_project_calls``): (caller, callee, line)
  calltree  ``graph --kind calltree --symbol F`` for every definition F: the callees of F with the number of calls
            (the edge's weight) and the callers of F; at depth 2 / 2 the weight of every direct edge

The calls are those **as written** (spec §6.1, §12.8: the syntactic form, not the semantic one of the JSON AST):
excess and overridden initializers, typeof and sizeof operands, array sizes of declarators and parameters count,
and a GNU range initializer counts once.  A callee of a project is resolved by the linker's rule of spec §7
(check_c_project.linker: static, inline definitions from clang's object file, strong / weak).  Functions defined
in system headers are not listed by Orion and only count as callers.  A file Clang rejects is left out.

Differences that are Orion's and not fixed yet are in KNOWN, by target and fact: they do not fail the run, and a
known one that is gone does (as check_c_pedantic's ``known`` / ``known but gone``).  Exit code 1 on any other
difference.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

import c_clang_oracle as oracle          # noqa: E402
import c_libclang_oracle as libclang     # noqa: E402
import check_c_cases                     # noqa: E402
import check_c_project as project        # noqa: E402

CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"
ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"

# {target name: {(fact, side, row as printed)}}
KNOWN = {
    # c_flow does not follow __builtin_choose_expr into its chosen side: the call gets no candidate (clang calls f
    # directly: `__builtin_choose_expr(1, f, g)(x)`); the graph builder's side, not the readers'
    "r24_mix.c": {("indirect-target", "clang only", "(('r24_mix.c', 11, 23, 'm8'), 'f')")},
    "bd5_calls_as_written.c": {("indirect-target", "clang only", "(('bd5_calls_as_written.c', 19, 28, 'choose'), 'f')")},
}


# -- Clang --------------------------------------------------------------------------------------------------------
_PASS = ("UNEXPOSED_EXPR", "PAREN_EXPR")


def _json_target(node):
    """The one function clang's Expr::getReferencedDeclOfCallee finds in a callee expression of the JSON AST
    (parentheses, implicit casts, ``*`` ``&`` ``__extension__``, a comma, the chosen side of
    __builtin_choose_expr / _Generic), or None."""
    while isinstance(node, dict):
        kind, inner = node.get("kind"), node.get("inner") or []
        if kind == "DeclRefExpr":
            ref = node.get("referencedDecl") or {}
            return ref.get("name") if ref.get("kind") == "FunctionDecl" else None
        if kind in ("ParenExpr", "ImplicitCastExpr", "ConstantExpr") and inner:
            node = inner[0]
        elif kind == "UnaryOperator" and node.get("opcode") in ("*", "&", "__extension__"):
            node = inner[0]
        elif kind == "BinaryOperator" and node.get("opcode") == ",":
            node = inner[1]
        elif kind == "ChooseExpr" and inner[0].get("kind") == "ConstantExpr":
            node = inner[1] if inner[0].get("value") != "0" else inner[2]
        elif kind == "GenericSelectionExpr":
            chosen = next((a for a in inner if a.get("kind") == "GenericAssociation" and a.get("selected")), None)
            node = chosen["inner"][-1] if chosen else None
        else:
            return None
    return None


def _json_extras(data):
    """From clang's JSON AST: {(line, col): static target} of every call, and {function name: [(line, col, callee)]}
    of the calls inside _Alignas(expr) — libclang does not visit attribute arguments (spec §12.8)."""
    targets, aligned = {}, {}

    def place(call):
        begin = oracle._begin(call)
        at = (begin.get("expansionLoc") or begin)["_at"]
        return at[1], oracle.char_column(*at)          # bytes -> characters

    for function in data.get("inner", ()):
        stack = [(function, False)]
        while stack:
            node, inside = stack.pop()
            if not isinstance(node, dict):
                continue
            if node.get("kind") == "CallExpr" and node.get("inner"):
                # (calls through an expression only: in `getf()(x)` both calls begin at the same place)
                if oracle.callee_name(node) is None:
                    found = _json_target(node["inner"][0])
                    if found is not None:
                        targets[place(node)] = found
                if inside:
                    aligned.setdefault(function.get("name"), []).append((*place(node), oracle.callee_name(node)))
            inside = inside or node.get("kind") == "AlignedAttr"
            stack.extend((child, inside) for child in oracle.children(node))
    return targets, aligned


def _symbols(path, flags, work):
    """(external, weak) symbol names of the object file clang makes of the .c, or None (no object)."""
    obj = os.path.join(work, "unit.o")
    args = [f for f in flags if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")]
    if subprocess.run(["clang", *args, "-c", "-o", obj, str(path)], capture_output=True).returncode:
        return None
    listing = subprocess.run(["llvm-nm", "--defined-only", "--format=posix", obj], check=True, capture_output=True,
                             text=True).stdout
    kinds = {line.split()[0]: line.split()[1] for line in listing.splitlines() if line.strip()}
    return {n for n, k in kinds.items() if k.isupper()}, {n for n, k in kinds.items() if k in "WwV"}


def clang_unit(path, options, extra):
    """[{name, file, system, linkage, inline_definition, weak, calls [(line, col, callee or None, static target)]}]
    of every function definition of one .c, or None if Clang rejects it."""
    if not Path(path).is_file():            # (a compile_commands.json entry whose file is gone)
        return None
    include_dirs = [str(Path(path).parent), *map(str, options.get("include_dirs", ()))]
    macros = [("U", u) for u in options.get("undefines", ())] + [("D", d) for d in options.get("defines", ())]
    forced = [flag for f in options.get("forced_includes", ()) for flag in ("-include", str(f))]
    system = [flag for d in options.get("system_include_dirs", ()) for flag in ("-isystem", str(d))]
    standard = ["-std=" + options["standard"]] if options.get("standard") else []
    flags, predef, sysroot = oracle.source_flags(str(TARGET), include_dirs, macros,
                                                 [*extra, *forced, *system])
    flags += standard
    try:
        tu, errors = libclang.parse(str(path), [f for f in flags
                                                if f not in ("-fsyntax-only", "-Xclang", "-ast-dump=json")])
        if errors:
            return None
        dump = subprocess.run(["clang", *flags, str(path)], capture_output=True, check=True)
        with tempfile.TemporaryDirectory() as work:
            symbols = _symbols(path, flags, work)
    finally:
        os.unlink(predef)
    data = oracle._loads(dump.stdout)
    oracle._LocState().walk(data)
    targets, aligned = _json_extras(data)
    cindex = libclang.load()
    functions, static = [], set()
    sysroot = os.path.abspath(sysroot)
    for cursor in tu.cursor.get_children():
        if cursor.kind != cindex.CursorKind.FUNCTION_DECL:
            continue
        if cursor.storage_class == cindex.StorageClass.STATIC:
            static.add(cursor.spelling)
        if not cursor.is_definition():
            continue
        tree, root = libclang.Tree(tu), libclang._tree(cursor)
        file = os.path.abspath(tree.expansion(cursor.location)[0])
        calls, stack = [], [root]
        while stack:
            node = stack.pop()
            if node.kind == "CALL_EXPR" and node.children:
                _, line, col = tree.expansion(node.begin)[:3]
                name = libclang._callee(node)
                calls.append((line, col, name, None if name else targets.get((line, col))))
            stack.extend(reversed(node.children))
        calls += [(line, col, name, None) for line, col, name in aligned.get(cursor.spelling, ())]
        functions.append({"name": cursor.spelling, "file": file, "system": file.startswith(sysroot),
                          "symbol": cursor.mangled_name, "calls": calls})
    for f in functions:
        f["linkage"] = "internal" if f["name"] in static else "external"
        symbol = f.pop("symbol")
        f["inline_definition"] = bool(symbols) and f["linkage"] == "external" and symbol not in symbols[0]
        f["weak"] = bool(symbols) and symbol in symbols[1]
    return functions


def expected_facts(units):
    """``units``: [functions of one unit] → definitions, callees and callers of each (unit, name)."""
    records = dict(enumerate(units))
    resolve = project.linker(records)[0]
    defined, callees, callers = {}, {}, {}
    for index, functions in records.items():
        for f in functions:
            key = (index, f["name"])
            defined[key] = f
            callees[key] = set()
            for _, _, name, _ in f["calls"]:
                if name is not None:
                    unit = resolve(index, name)
                    callees[key].add(("outside", name) if unit is None else (unit, name))
    for key, targets in callees.items():
        for target in targets:
            callers.setdefault(target, set()).add(key)
    return defined, callees, callers


# -- Orion --------------------------------------------------------------------------------------------------------
def orion_facts(paths, folder, options):
    """The facts as the readers report them.  ``folder``: a project (else ``paths`` is one file)."""
    from orionparser.backends import c as backend
    from orionparser.graph import lists
    from orionparser.graph import model as M
    from orionparser.graph.cache import load_or_build
    from orionparser.graph.project import build_project
    from orionparser.graph.views import build_view

    if folder is None:
        path = Path(paths[0])
        include_dirs = options.get("include_dirs", ())
        defines = options.get("defines", ())
        g = load_or_build(path, use_cache=False, tolerant=True, root=path.parent, include_dirs=include_dirs,
                          defines=defines)
        args = argparse.Namespace(no_cache=True, cache_dir=None, include_dirs=include_dirs, defines=defines,
                                  strict=False)
        summary = backend._c_summary(path, args, path.parent)
    else:
        g = build_project(folder, use_cache=False, tolerant=True, **options)
        summary = backend._project_calls(g)
    facts = {"list-functions": [], "list-calls": [], "list-indirect": [], "analyze": [], "calltree": [], "calltree-weights": []}
    for row in lists.build_rows(g, "functions"):
        if row["definition"] == "definition" and row["callers"] is not None:
            facts["list-functions"].append((row["name"], Path(row["file"]).name, row["callers"], row["callees"]))
    candidates, pointer_calls = {}, Counter()
    for row in lists.build_rows(g, "calls"):
        file = Path(row["file"]).name
        if row["resolved"] == M.FUNCPTR:
            facts["list-indirect"].append((file, row["line"], row["col"], row["caller"]))
            candidates[(file, row["line"], row["col"], row["caller"])] = \
                set(filter(None, (row.get("candidates") or "").split("; ")))
            pointer_calls[(row["caller"], row["callee"], row["line"])] += 1
        else:
            facts["list-calls"].append((file, row["line"], row["col"], row["caller"], row["callee"]))
    for detail in summary["call_details"]:
        key = (detail["caller"], detail["callee"], detail["line"])
        if detail["certainty"] == M.CANDIDATE or detail.get("resolution") == M.INDIRECT:
            continue
        if detail["certainty"] == M.UNRESOLVED_CALL and pointer_calls[key]:
            pointer_calls[key] -= 1         # a call through a pointer with no candidate: list-indirect has it
            continue
        facts["analyze"].append(key)
    nodes = g.nodes
    for func, data in nodes(data=True):
        if data["kind"] != M.FUNC or not data.get("is_definition") or data.get("in_system_header"):
            continue
        view = build_view(g, "calltree", data["name"], file=data["file"], depth=1, caller_depth=1)
        center = next(n for n in view["nodes"] if n["metrics"].get("center"))
        if center["id"] != func:
            continue            # (another definition of this name in this file: the figure picks one of them)
        boxes = {n["id"]: n for n in view["nodes"]}
        named = [e for e in view["edges"] if e["type"] == "call" and
                 (e["certainty"] == M.CERTAIN or boxes[e["to"]].get("reason") == M.REASON_IMPLICIT)]
        down = tuple(sorted((boxes[e["to"]]["label"], e["weight"]) for e in named if e["from"] == func))
        up = tuple(sorted({boxes[e["from"]]["label"] for e in named if e["to"] == func}))
        facts["calltree"].append(((data["name"], Path(data["file"]).name), down, up))
        # at the default depth 2 / 2, the weight of every direct edge (a call on a cycle of two or three functions
        # is met by both walks only there)
        deep = build_view(g, "calltree", data["name"], file=data["file"])
        boxes = {n["id"]: n for n in deep["nodes"]}
        facts["calltree-weights"].extend(
            ((boxes[e["from"]]["label"], Path(nodes[e["from"]]["file"]).name), boxes[e["to"]]["label"], e["weight"])
            for e in deep["edges"] if e["type"] == "call" and e["certainty"] == M.CERTAIN)
    return facts, candidates


def compare(units, paths, folder, options, rejected=()):
    """{fact: {"clang only": [...], "orion only": [...]}} of the facts that differ."""
    defined, callees, callers = expected_facts(units)
    ours, candidates = orion_facts(paths, folder, options)
    main = None if folder is not None else Path(paths[0]).name
    facts = {"list-functions": [], "list-calls": [], "list-indirect": [], "analyze": []}
    trees, indirect_targets = {}, []
    for key, f in defined.items():
        name, file = f["name"], Path(f["file"]).name
        if f["system"]:
            continue
        down = tuple(sorted(Counter(name for _, _, name, _ in f["calls"] if name is not None).items()))
        up = tuple(sorted({c[1] for c in callers.get(key, ())}))
        trees.setdefault((name, file), set()).add((down, up))
        facts["list-functions"].append((name, file, len(callers.get(key, ())), len(callees[key])))
        for line, col, callee, target in f["calls"]:
            if callee is None:
                facts["list-indirect"].append((file, line, col, name))
                if target is not None:
                    indirect_targets.append(((file, line, col, name), target))
            else:
                facts["list-calls"].append((file, line, col, name, callee))
                if main is None or file == main:        # analyze of one file reports the functions of that file
                    facts["analyze"].append((name, callee, line))
    differences = {}

    def differ(what, missing, extra):
        missing, extra = list(missing), list(extra)
        if missing or extra:
            differences[what] = {"clang only": sorted(map(str, missing)), "orion only": sorted(map(str, extra))}

    skipped = {Path(p).name for p in rejected}
    for what, expected in facts.items():
        rows = ours[what]
        if what == "list-functions":
            rows = [r for r in rows if r[1] not in skipped]
        elif what.startswith("list-"):
            rows = [r for r in rows if r[0] not in skipped]
        theirs, mine = Counter(expected), Counter(rows)
        differ(what, (theirs - mine).elements(), (mine - theirs).elements())
    differ("indirect-target", [(at, target) for at, target in indirect_targets if target not in
                               candidates.get(at, ())], ())
    # the weight of a call-tree edge also counts the calls through a pointer that have the callee as a candidate
    # (list-indirect has checked those calls)
    pointed = Counter((file, caller, name) for (file, _, _, caller), names in candidates.items() for name in names)
    wrong = []
    for key, down, up in ours["calltree"]:
        if key not in trees:
            continue
        name, file = key
        expected = {(tuple((callee, count + pointed[(file, name, callee)]) for callee, count in d), u)
                    for d, u in trees[key]}
        if (down, up) not in expected:
            wrong.append((key, down, up, "clang: " + str(sorted(trees[key]))))
    differ("calltree", [], wrong)
    written = {}
    for f in defined.values():
        key = (f["name"], Path(f["file"]).name)
        counts = Counter(name for _, _, name, _ in f["calls"] if name is not None)
        for name, count in counts.items():
            written.setdefault((key, name), set()).add(count + pointed[(key[1], key[0], name)])
    differ("calltree-weights", [], {(key, callee, weight, "clang: " + str(sorted(written.get((key, callee), ()))))
                                   for key, callee, weight in ours["calltree-weights"]
                                   if weight not in written.get((key, callee), ())})
    return differences


def _tiers(path, options, extra):
    for lenient in ([], oracle.LENIENT_FLAGS):
        functions = clang_unit(path, options, [*lenient, *extra])
        if functions is not None:
            return functions
    return None


def check_target(target, work):
    """(status, differences) of one case file or project folder."""
    if target.is_file():
        functions = _tiers(target, {}, check_c_cases.case_clang_flags(target))
        if functions is None:
            return "clang rejects", {}
        return "compared", compare([functions], [target], None, {})
    from orionparser.graph.project import collect_units
    copy = project.copy_project(target, work)
    units, _, _ = collect_units(copy)
    results, paths, rejected = [], [], []
    for path, options in units:
        functions = _tiers(path, options, [])
        if functions is None:
            rejected.append(path)
            continue
        results.append(functions)
        paths.append(path)
    return "compared", compare(results, paths, copy, {}, rejected)


def check_corpus(name, manifest):
    """[(target name, status, differences)]: every file of a corpus alone and, for zlib / lua, the project."""
    corpus = manifest["corpora"][name]
    override = project.gcc_override_defines(manifest.get("cpp_flags") or project._fetch_module().CPP_FLAGS)
    options = {"include_dirs": corpus["include_dirs"], "defines": override + list(corpus["defines"]),
               "undefines": [d.split("=")[0] for d in override]}
    files = [Path(f) for f in corpus["files"]]
    results = []
    for path in files:
        label = f"{name}/{path.name}"
        functions = _tiers(path, options, [])
        if functions is None:
            yield label, "clang rejects", {}, None
            continue
        results.append((path, functions))
        yield label, "compared", None, (lambda p=path, f=functions:
                                        compare([f], [p], None, {k: options[k] for k in ("include_dirs", "defines")}))
    if name in ("zlib", "lua"):
        def whole():
            paths = [p for p, _ in results]
            return compare([f for _, f in results], paths, paths, options)
        yield f"{name} (project)", "compared", None, whole


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", help="names containing this")
    parser.add_argument("--corpus", action="append", help="zlib / lua / c-testsuite instead of the cases")
    parser.add_argument("--show", type=int, default=6)
    parser.add_argument("--json", help="write {name: {status, differences}} here; a file that is there is resumed")
    args = parser.parse_args(argv)
    report = {}
    if args.json and Path(args.json).exists():
        report = json.loads(Path(args.json).read_text(encoding="utf-8"))

    def cases(work):
        targets = sorted(CASES.glob("*.c")) + sorted(p for p in project.CASES.iterdir() if p.is_dir())
        for target in targets:
            yield target.name, "compared", None, lambda t=target: check_target(t, work)

    def corpora():
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        for name in args.corpus:
            yield from check_corpus(name, manifest)

    unknown, gone = [], []
    with tempfile.TemporaryDirectory() as work:
        for name, status, differences, run in corpora() if args.corpus else cases(work):
            if args.only and not any(o in name for o in args.only):
                continue
            if name in report:
                status, differences = report[name]["status"], report[name]["differences"]
            elif run is not None:
                try:
                    found = run()
                    status, differences = found if isinstance(found, tuple) else (status, found)
                except Exception as error:
                    status, differences = f"failed: {type(error).__name__}: {str(error)[:150]}", {}
            report[name] = {"status": status, "differences": differences}
            if args.json:
                Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            found = {(what, side, row) for what, sides in differences.items()
                     for side, rows in sides.items() for row in rows}
            known = KNOWN.get(name, set())
            if found - known or status.startswith("failed"):
                unknown.append(name)
                print(f"{name}: {status}")
                for what, side, row in sorted(found - known)[:args.show]:
                    print(f"    {what} {side}: {row}")
            gone += [(name, *entry) for entry in known - found]
    statuses = Counter(r["status"].split(":")[0] for r in report.values())
    known_found = [n for n, r in report.items() if r["differences"] and n not in unknown]
    for entry in gone:
        print("known but gone:", *entry)
    print(f"total {len(report)}: {dict(statuses)}; differing {len(unknown)}; "
          f"only known differences {len(known_found)} {known_found}; known but gone {len(gone)}")
    return 1 if unknown or gone else 0


if __name__ == "__main__":
    sys.exit(main())
