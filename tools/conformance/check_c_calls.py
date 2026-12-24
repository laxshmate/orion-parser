"""Check the caller / callee relations Orion *reports* against Clang (docs/specs/c-property-graph-spec.md §12.7).

    python tools/conformance/check_c_calls.py                 # every tests/conformance/c_cases/*.c and c_projects/*
    python tools/conformance/check_c_calls.py --only bd1 --only p14 [--show 20] [--json out.json]

check_c_graph / check_c_cases / check_c_project read the *graph* with walks of their own, and check_c_lists
compares only the declarations of ``list``.  This one goes through the readers a user sees and compares what
they say with Clang's AST of the same .c files (clang preprocesses them itself with the target profile):

  list      ``list --kind functions``: callers / callees of every function definition
            ``list --kind calls``: (line, col, caller, callee) of every call of a named function
  analyze   the call_tree of one file (``_c_summary``) or of a project (``_project_calls``): (caller, callee, line)
  calltree  ``graph --kind calltree --symbol F`` for every definition F: the callees and callers of F

A callee of a project is resolved like the linker (static in the unit, else the first external definition;
projects with inline, weak or duplicate definitions are what check_c_project compares).  Calls through function
pointers are not compared (Clang names no callee).
Orion reads a function body as written and Clang's AST is the semantic form (spec §12.8): calls in excess or
overridden initializers, typeof operands, a definition's parameter array sizes and calls through an expression
are reported by Orion only, and weak / inline definitions are resolved by this check's simpler rule.  Such
differences remain on a full run; what a change must show is that no file differs more than before.  A file Clang rejects is reported and left out.
Exit code 1 on any difference.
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
import check_c_project as project        # noqa: E402

CASES = HERE.parents[1] / "tests" / "conformance" / "c_cases"
ROOT = Path(os.environ.get("ORION_C_CORPUS", "C:/tmp/orion-c-corpus"))
TARGET = ROOT / "target" / "gnu-11.4-glibc-2.35"


# -- Clang --------------------------------------------------------------------------------------------------------
def clang_unit(path, options, extra):
    """(functions [{name, file, static, calls [(line, col, callee)]}], names declared static) of one .c, or None
    if Clang rejects it."""
    include_dirs = [str(Path(path).parent), *map(str, options.get("include_dirs", ()))]
    macros = [("U", u) for u in options.get("undefines", ())] + [("D", d) for d in options.get("defines", ())]
    forced = [flag for f in options.get("forced_includes", ()) for flag in ("-include", str(f))]
    system = [flag for d in options.get("system_include_dirs", ()) for flag in ("-isystem", str(d))]
    flags, predef, _ = oracle.source_flags(str(TARGET), include_dirs, macros, [*extra, *forced, *system])
    try:
        proc = subprocess.run(["clang", *flags, str(path)], capture_output=True)
    finally:
        os.unlink(predef)
    if proc.returncode != 0 or any(oracle.DIAG.match(line) for line in
                                   proc.stderr.decode("utf-8", "replace").splitlines()):
        return None
    data = oracle._loads(proc.stdout)
    oracle._LocState().walk(data)
    functions, static = [], set()
    for node in data.get("inner", ()):
        if node.get("kind") != "FunctionDecl" or node.get("isImplicit"):
            continue
        if node.get("storageClass") == "static":
            static.add(node["name"])
        body = next((c for c in node.get("inner") or () if c.get("kind") == "CompoundStmt"), None)
        if body is None:
            continue
        loc = node.get("loc") or {}
        at = (loc.get("expansionLoc") or loc)["_at"]
        calls, stack = [], [body]
        while stack:
            item = stack.pop()
            if not isinstance(item, dict):
                continue
            if item.get("kind") == "CallExpr":
                name = oracle.callee_name(item)
                if name is not None:
                    begin = oracle._begin(item)
                    place = (begin.get("expansionLoc") or begin)["_at"]
                    calls.append((place[1], oracle.char_column(*place), name))     # bytes -> characters
            stack.extend(reversed(oracle.children(item)))
        functions.append({"name": node["name"], "file": os.path.abspath(at[0]), "calls": calls})
    for function in functions:
        function["static"] = function["name"] in static
    return functions


def expected_facts(units):
    """``units``: [functions of one unit].  {name of each fact: Counter}."""
    external = {}
    for index, functions in enumerate(units):
        for f in functions:
            if not f["static"]:
                external.setdefault(f["name"], (index, f["name"]))
    defined, callees, callers = {}, {}, {}
    for index, functions in enumerate(units):
        own = {f["name"] for f in functions}
        for f in functions:
            key = (index, f["name"])
            defined[key] = f
            targets = set()
            for _, _, name in f["calls"]:
                target = key[:1] + (name,) if name in own else external.get(name, ("outside", name))
                targets.add(target)
            callees[key] = targets
    for key, targets in callees.items():
        for target in targets:
            callers.setdefault(target, set()).add(key)
    facts = {"list-functions": Counter(), "list-calls": Counter(), "analyze": Counter(), "calltree": Counter()}
    for key, f in defined.items():
        name, file = f["name"], Path(f["file"]).name
        facts["list-functions"][(name, file, len(callers.get(key, ())), len(callees[key]))] += 1
        for line, col, callee in f["calls"]:
            facts["list-calls"][(line, col, name, callee)] += 1
            facts["analyze"][(name, callee, line)] += 1
    return facts, defined, callees, callers


# -- Orion --------------------------------------------------------------------------------------------------------
def orion_facts(paths, folder, expected_defined):
    """The same facts as the readers report them.  ``folder``: a project (else ``paths`` is one file)."""
    from orionparser.backends import c as backend
    from orionparser.graph import lists
    from orionparser.graph import model as M
    from orionparser.graph.cache import load_or_build
    from orionparser.graph.project import build_project
    from orionparser.graph.views import build_view

    if folder is None:
        path = Path(paths[0])
        g = load_or_build(path, use_cache=False, tolerant=True, root=path.parent)
        args = argparse.Namespace(no_cache=True, cache_dir=None, include_dirs=(), defines=(), strict=False)
        summary = backend._c_summary(path, args, path.parent)
    else:
        g = build_project(folder, use_cache=False, tolerant=True)
        summary = backend._project_calls(g)
    facts = {"list-functions": Counter(), "list-calls": Counter(), "analyze": Counter(), "calltree": Counter()}
    for row in lists.build_rows(g, "functions"):
        if row["definition"] == "definition" and row["callers"] is not None:
            facts["list-functions"][(row["name"], Path(row["file"]).name, row["callers"], row["callees"])] += 1
    for row in lists.build_rows(g, "calls"):
        if row["resolved"] != M.FUNCPTR:
            facts["list-calls"][(row["line"], row["col"], row["caller"], row["callee"])] += 1
    for detail in summary["call_details"]:
        if detail["certainty"] != M.CANDIDATE and detail.get("resolution") != M.INDIRECT:
            facts["analyze"][(detail["caller"], detail["callee"], detail["line"])] += 1
    views = {}
    nodes = g.nodes
    for func, data in nodes(data=True):
        if data["kind"] != M.FUNC or not data.get("is_definition"):
            continue
        view = build_view(g, "calltree", data["name"], file=data["file"], depth=1, caller_depth=1)
        center = next(n for n in view["nodes"] if n["metrics"].get("center"))
        if center["id"] != func:
            continue            # (a second static of this name: the figure picks one of them)
        labels = {n["id"]: n["label"] for n in view["nodes"]}
        down = frozenset(labels[e["to"]] for e in view["edges"] if e["from"] == func and e["type"] == "call")
        up = frozenset(labels[e["from"]] for e in view["edges"] if e["to"] == func and e["type"] == "call")
        views[(data["name"], Path(data["file"]).name)] = (down, up)
    facts["calltree"] = views
    return facts


def compare(units, paths, folder):
    facts, defined, callees, callers = expected_facts(units)
    ours = orion_facts(paths, folder, defined)
    # the calltree of one definition per (name, file): the callee names and the caller names
    theirs = {}
    for key, f in defined.items():
        theirs.setdefault((f["name"], Path(f["file"]).name),
                          (frozenset(t[1] for t in callees[key]), frozenset(c[1] for c in callers.get(key, ()))))
    facts["calltree"] = Counter((k, tuple(sorted(a)), tuple(sorted(b))) for k, (a, b) in theirs.items()
                                if k in ours["calltree"])
    ours["calltree"] = Counter((k, tuple(sorted(a)), tuple(sorted(b))) for k, (a, b) in ours["calltree"].items())
    if folder is None:          # analyze of one file reports the functions of that file
        main = Path(paths[0]).name
        names = {f["name"] for f in defined.values() if Path(f["file"]).name == main}
        facts["analyze"] = Counter({k: n for k, n in facts["analyze"].items() if k[0] in names})
    differences = {}
    for what in facts:
        missing, extra = facts[what] - ours[what], ours[what] - facts[what]
        if missing or extra:
            differences[what] = {"clang only": sorted(map(str, missing.elements())),
                                 "orion only": sorted(map(str, extra.elements()))}
    return differences


def check_target(target, work):
    """(status, differences) of one case file or project folder."""
    if target.is_file():
        import check_c_cases
        extra = check_c_cases.case_clang_flags(target)
        for lenient in ([], oracle.LENIENT_FLAGS):
            functions = clang_unit(target, {}, [*lenient, *extra])
            if functions is not None:
                break
        else:
            return "clang rejects", {}
        return "compared", compare([functions], [target], None)
    copy = project.copy_project(target, work)
    from orionparser.graph.project import collect_units
    units, _, _ = collect_units(copy)
    results = []
    for path, options in units:
        for lenient in ([], oracle.LENIENT_FLAGS):
            functions = clang_unit(path, options, lenient)
            if functions is not None:
                break
        else:
            continue
        results.append(functions)
    return "compared", compare(results, [p for p, _ in units], copy)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", action="append", help="names containing this")
    parser.add_argument("--show", type=int, default=6)
    parser.add_argument("--json", help="write {name: {status, differences}} here")
    args = parser.parse_args(argv)
    targets = sorted(CASES.glob("*.c")) + sorted(p for p in project.CASES.iterdir() if p.is_dir())
    if args.only:
        targets = [t for t in targets if any(o in t.name for o in args.only)]
    report = {}
    with tempfile.TemporaryDirectory() as work:
        for target in targets:
            try:
                status, differences = check_target(target, work)
            except Exception as error:
                status, differences = f"failed: {type(error).__name__}: {str(error)[:150]}", {}
            report[target.name] = {"status": status, "differences": differences}
            if differences or status.startswith("failed"):
                print(f"{target.name}: {status}")
                for what, sides in differences.items():
                    for side, rows in sides.items():
                        for row in rows[:args.show]:
                            print(f"    {what} {side}: {row}")
    statuses = Counter(r["status"].split(":")[0] for r in report.values())
    differing = [n for n, r in report.items() if r["differences"]]
    totals = Counter(what for r in report.values() for what in r["differences"])
    print(f"total {len(report)}: {dict(statuses)}; differing {len(differing)} {dict(totals)}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if differing or statuses.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
