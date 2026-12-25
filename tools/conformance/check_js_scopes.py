"""JavaScript scopes and names against V8 running the cases of tests/conformance/js_scope_cases (spec §15.2).

    python tools/conformance/check_js_scopes.py [--only NAME …] [--verbose]

For every case:

* at every ``debugger`` statement, the graph's scopes from there outwards are V8's (Inspector ``scopeChain``): their
  kinds, their order and their names.  Inside the running function every name is compared; of the functions around it
  V8 keeps the names inner functions use or a direct eval can see, which must be the ones with ``captured`` or
  ``written_by_eval`` in the graph;
* an exception that ends the case: ``Cannot access 'x' before initialization`` must stand at a ``Use`` with
  ``maybe_tdz``, ``x is not defined`` at a ``Use`` of an undeclared name;
* ``Assignment to constant variable``: at a write to a binding with ``mutable=False``;
* the closures the iterations of a loop make see values of their own exactly when the variable has ``per_iteration``;
* ``this`` / ``new.target``: the value at every use is one its ``binds_to`` had, and the uses with other values are
  bound elsewhere;
* the marks of §6.5 to §6.7 (the cases ``marks/…``): the program says whether the effect happened, the graph has the
  mark exactly then (``mark_of``).

Exit code 1 when anything differs.
"""
from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

from check_js_names import Names  # noqa: E402
from js_scope_cases import read_cases  # noqa: E402
from orionparser.graph import js_model as J  # noqa: E402
from orionparser.graph import model as M  # noqa: E402
from orionparser.graph.js_builder import build_js_graph  # noqa: E402

TYPES = {J.S_BLOCK: "block", J.S_FOR: "block", J.S_SWITCH: "block", J.S_BODY: "block", J.S_CATCH: "catch",
         J.S_WITH: "with"}


def scopes_at(g, names, offset):
    """The graph's scopes around an offset, innermost first."""
    best = None
    for node, data in g.nodes(data=True):
        if data["kind"] in (M.FILE, M.FUNC, M.TYPE) or data["kind"] == M.BLOCK:
            start, end = data["range"]
            if start <= offset < end:
                key = (end - start, -len(reach(names, node)))       # of one range: the inner one
                if best is None or key < best[0]:
                    best = (key, node)
    return list(names.scope_chain(best[1]))


def reach(names, node):
    out = []
    while node is not None:
        out.append(node)
        node = names.parent.get(node)
    return set(out)


def needed(g, var):
    """V8 leaves out what nothing uses: a function of a block, a ``var`` without a value."""
    data = g.nodes[var]
    if data["decl_kind"] not in (J.D_FUNCTION, J.D_VAR):
        return True
    edges = [d for _, _, d in g.in_edges(var, data=True) if d["layer"] == M.REF]
    if data["decl_kind"] == J.D_VAR and any(d["access"] == J.A_BIND and d["init"] for d in edges):
        return True
    return any(d["access"] != J.A_BIND for d in edges) or any(
        d["layer"] == M.REF and d["access"] == J.A_ANNEXB for _, _, d in g.out_edges(var, data=True))


def expected_chain(g, names, chain):
    """[(type, names that must be there, names that may be there, may there be others)] for V8's scopes, innermost
    first, without the global one."""
    nodes = g.nodes
    by_scope = collections.defaultdict(set)
    for (scope, name), var in names.vars.items():
        by_scope[scope].add(var)
    out = []
    own = True                          # still inside the function that is running
    evals = False                       # a direct eval keeps every name around it
    for scope in chain:
        data = nodes[scope]
        evals = evals or bool({"eval", "strict-eval"} & set(data.get("dynamic_scope", ())))
        everything = {nodes[v]["name"] for v in by_scope[scope]}
        required = {nodes[v]["name"] for v in by_scope[scope] if evals or needed(g, v)}
        captured = {nodes[v]["name"] for v in by_scope[scope] if nodes[v]["captured"] or nodes[v].get("written_by_eval")}
        extra = "eval" in data.get("dynamic_scope", ())
        if data["kind"] == M.FILE:
            if data["goal"] == J.SCRIPT:
                lexical = {nodes[v]["name"] for v in by_scope[scope] if not nodes[v]["global_object"]}
                out.append(("script", lexical, lexical, False))
            elif data["goal"] == J.MODULE:
                everything.discard(J.DEFAULT_EXPORT)
                out.append(("module", required & everything if own else captured - {J.DEFAULT_EXPORT}, everything, False))
            else:
                must = required if own else captured
                out.append(("local" if own else "closure", must, everything if own else captured | {"arguments"}, extra))
            break
        if data["kind"] == M.TYPE:
            used = {nodes[v]["name"] for v in by_scope[scope]
                    if any(d["layer"] == M.REF and d["access"] != J.A_BIND for _, _, d in g.in_edges(v, data=True))}
            must = everything if evals else used
            out.append(("block", must, everything, False))
        elif data["kind"] == M.FUNC:
            split = own and (data["func_kind"] == J.F_STATIC or not data["simple_params"])
            out.append(("block+local" if split else "local" if own else "closure",
                        required if own else captured,
                        everything | ({"arguments"} if evals or any(
                            nodes[v].get("written_by_eval") for v in by_scope[scope]) else set()) if own else captured | {"arguments"} | {
                            nodes[v]["name"] for v in by_scope[scope] if nodes[v].get("aliased_by_arguments")}, extra))
            own = False
        elif data["scope_kind"] == J.S_FN_NAME:
            # V8 has the function's own name in the scope of the function
            if out and out[-1][0] in ("block+local", "local", "closure"):
                kind, must, may, extra = out.pop()
                out.append((kind, must, may | everything, extra))
        elif data["scope_kind"] == J.S_WITH:
            out.append(("with", set(), None, True))
        else:
            kind = "block" if data.get("simple_param") is False else TYPES[data["scope_kind"]]
            out.append((kind, required if own else captured, everything if own else captured, extra))
    return out


def match(mine, theirs):
    """Do V8's scopes fit the graph's?  A scope of the graph nothing uses can be missing in V8's list."""
    if not mine:
        return not theirs
    kind, must, may, extra = mine[0]
    if kind == "block+local":
        # V8 puts the body's names of a function whose parameters are not plain names, and of a static block, in a
        # scope of their own; the language does so only when a parameter has an expression (ES §10.2.11)
        if len(theirs) > 1 and theirs[0][0] == "block" and theirs[1][0] == "local" and match(
                [("local", must, may, extra), *mine[1:]], [("local", theirs[0][1] | theirs[1][1]), *theirs[2:]]):
            return True
        kind = "local"
    if theirs and theirs[0][0] == kind:
        found = theirs[0][1]
        if must <= found and (extra or found <= may) and match(mine[1:], theirs[1:]):
            return True
    return not must and kind not in ("local", "with") and match(mine[1:], theirs)


def compare_pause(g, names, offset, theirs):
    mine = expected_chain(g, names, scopes_at(g, names, offset))
    theirs = [(kind, set(found)) for kind, found in theirs if found or kind in ("local", "with")]
    if match(mine, theirs):
        return []
    return [f"V8 has {[(k, sorted(f)) for k, f in theirs]}, the graph "
            f"{[(m[0], sorted(m[1]), sorted(m[2] or ())) for m in mine]}"]


def watch(source, g):
    """The source with ``$enter(binder, value)`` where a binder starts and ``$use(k, value)`` around the uses."""
    units = source.encode("utf-16-le")
    nodes = g.nodes
    edits, uses = [], {}
    binders = {}
    for number, (node, data) in enumerate(n for n in nodes(data=True) if n[1].get("binds_to")):
        if data["type"] == J.OPE_SUPER or data.get("name") == "import.meta":
            continue
        what = "new.target" if data["type"] == J.OPE_META else "this"
        uses[f"{number}"] = (node, what, data["binds_to"])
        binders[data["binds_to"]] = True
        edits.append((data["range"][0], data["range"][1], f"$use('{number}', {what})"))
    for index, (node, data) in enumerate(nodes(data=True)):
        # every function, not only the binders: a value must be told apart from the others'
        if data["kind"] == M.FILE:
            edits.append((0, 0, f"$enter('{index}:this', this);"))
        elif data["kind"] == M.FUNC and data["func_kind"] != J.F_ARROW:
            both = f"$enter('{index}:this', this)"
            if data["func_kind"] != J.F_FIELD:
                both += f", $enter('{index}:new.target', new.target)"
            if data["func_kind"] == J.F_FIELD:
                edits.append((data["range"][0], data["range"][0], f"({both}, "))
                edits.append((data["range"][1], data["range"][1], ")"))
            elif data["func_kind"] == J.F_STATIC:
                at = data["range"][0] + units[2 * data["range"][0]:].decode("utf-16-le").index("{") + 1
                edits.append((at, at, both + ";"))
            else:
                body = next(v for _, v, d in g.out_edges(node, data=True)
                            if d["layer"] == M.AST and nodes[v]["kind"] == M.BLOCK)
                at = nodes[body]["range"][0] + 1
                derived = data["func_kind"] == J.F_CONSTRUCTOR and "super(" in nodes[body]["text"]
                if derived:
                    at += units[2 * at:].decode("utf-16-le").index("super()") + len("super();")
                edits.append((at, at, both + ";"))
    order = {"$enter": 0, "($ente": 0, "$use('": 1, ")": 2}
    edits.sort(key=lambda e: (e[0], e[1] != e[0], order.get(e[2][:6], 0)))
    out, last = "", 0
    for start, end, text in edits:
        out += units[2 * last:2 * start].decode("utf-16-le") + text
        last = end
    index_of = {node: str(i) for i, node in enumerate(nodes)}
    return out + units[2 * last:].decode("utf-16-le"), uses, index_of


def mark_of(name, g):
    """(what a case ``marks/…`` is about, what the graph says of it): to be compared with the program's own answer."""
    what = name.split("/")[1].split("-")[0]
    data = [d for _, d in g.nodes(data=True)]
    params = [d for d in data if d["kind"] == M.VAR and d["decl_kind"] in (J.D_PARAM, J.D_WRAPPER)]
    if what == "indirect":              # code ran in the global scope that is not in the file
        found = "indirect-eval" in next(d for d in data if d["kind"] == M.FILE).get("dynamic_scope", ())
    elif what == "alias":               # a write to arguments[0] changed the parameter
        found = any(d.get("aliased_by_arguments") for d in params)
    elif what == "written":             # an eval gave a variable another value: the one the last use reads
        last = max((g.nodes[u]["range"][0], v) for u, v, d in g.edges(data=True)
                   if d["layer"] == M.REF and g.nodes[u]["kind"] == M.USE)
        found = bool(g.nodes[last[1]].get("written_by_eval"))
    elif what == "copied":              # the function of a block is the value of the name outside it too
        found = any(d.get("access") == J.A_ANNEXB for _, _, d in g.edges(data=True))
    elif what == "known":               # the names can be read
        found = not any(d["kind"] == M.UNRESOLVED for d in data)
    else:                               # which argument the parameter ``a`` has
        found = next(d["param_index"] for d in params if d["name"] == "a")
    return what, found


def check(case, row, g, uses, index_of):
    names = Names(g)
    nodes = g.nodes
    problems = list(J.validate_js_graph(g))
    counts = collections.Counter(pauses=len(row["pauses"]))
    for offset, theirs in row["pauses"]:
        counts["scopes"] += len(theirs)
        problems += [f"at {offset}: {p}" for p in compare_pause(g, names, offset, theirs)]
    error = row["error"]
    if error and error.get("name") == "ReferenceError":
        message = error["message"]
        # the position is that of the name or of the statement it is in
        name = message.split("'")[1] if "'" in message else message.split(" ")[0]
        near = sorted((abs(start - error["offset"]), node) for start, node in names.uses.items()
                      if nodes[node]["name"] == name)
        use = near[0][1] if near else None
        if "before initialization" in message:
            counts["tdz-errors"] += 1
            if use is None or not nodes[use].get("maybe_tdz"):
                problems.append(f"{message} at {error['offset']}: no maybe_tdz there")
        elif "is not defined" in message:
            counts["undeclared-errors"] += 1
            if use is None or not names.undeclared(names.target[use]):
                problems.append(f"{message} at {error['offset']}: the graph has a binding")
    if error and error.get("message") == "Assignment to constant variable.":
        counts["constant-errors"] += 1
        near = sorted((abs(start - error["offset"]), node) for start, node in names.uses.items()
                      if nodes[node]["access"] in (J.A_WRITE, J.A_READWRITE))
        if not near or nodes[names.target[near[0][1]]].get("mutable") is not False:
            problems.append(f"a write at {error['offset']} was refused, the graph has a mutable binding")
    elif not error:             # strict code that ran to its end: no write to an immutable binding
        for node in names.uses.values():
            if nodes[node]["access"] in (J.A_WRITE, J.A_READWRITE) and nodes[names.target[node]].get("mutable") is False \
                    and nodes[names.target[node]]["decl_kind"] != J.D_FN_NAME and "try" not in case["source"]:
                problems.append(f"{node}: a write to an immutable binding did not fail")
    if case["name"].startswith("loops/"):
        counts["loops"] += 1
        fresh = len({json.dumps(value) for value in row["result"]}) > 1
        for var, data in nodes(data=True):
            if data["kind"] == M.VAR and nodes[data["scope"]].get("scope_kind") == J.S_FOR and data["captured"]:
                if bool(data.get("per_iteration")) != fresh:
                    problems.append(f"{var}: closures of the iterations saw {row['result']}")
    if case["name"].startswith("marks/"):
        counts["marks"] += 1
        what, found = mark_of(case["name"], g)
        if error or found != row["result"]:
            problems.append(f"{what}: the graph says {found}, V8 {error or row['result']}")
    if uses:
        if row.get("watchedError"):
            problems.append(f"the watched form failed: {row['watchedError']}")
        entered, used = row["values"]["entered"], row["values"]["used"]
        for key, (node, what, binder) in uses.items():
            if key not in used:
                problems.append(f"{node}: {what} did not run")
                continue
            mine = set(entered.get(f"{index_of[binder]}:{what}", ()))
            counts["receivers"] += 1
            if nodes[binder]["kind"] == M.FUNC and nodes[binder]["func_kind"] == J.F_FIELD and what == "new.target":
                continue
            if not set(used[key]) <= mine:
                problems.append(f"{node}: {what} was {used[key]}, in {binder} it is {sorted(mine)}")
    return problems, counts


def run(cases):
    jobs, graphs = [], []
    for case in cases:
        g = build_js_graph(case["source"], path="case.js", goal=case["goal"])
        job = {"source": case["source"], "goal": case["goal"]}
        uses, index_of = {}, {}
        if case["name"].startswith("this/"):
            job["watched"], uses, index_of = watch(case["source"], g)
        jobs.append(job)
        graphs.append((g, uses, index_of))
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "in.json"), Path(folder, "out.json")
        source.write_text(json.dumps(jobs), encoding="utf-8")
        done = subprocess.run(["node", "--no-warnings", "--experimental-vm-modules", str(HERE / "js_scopes_oracle.cjs"),
                               str(source), str(target)], capture_output=True, text=True, encoding="utf-8", cwd=HERE)
        if done.returncode or not target.exists():
            raise RuntimeError(done.stdout[-500:] + done.stderr[-1500:])
        rows = json.loads(target.read_text(encoding="utf-8"))
    return [(case, row, *check(case, row, *graph)) for case, row, graph in zip(cases, rows, graphs)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    cases = [c for c in read_cases() if not args.only or c["name"] in args.only]
    total = collections.Counter()
    failed = 0
    for case, row, problems, counts in run(cases):
        total.update(counts)
        if args.verbose:
            print(case["name"], json.dumps(row, ensure_ascii=False))
        if problems:
            failed += 1
            print(f"! {case['name']}")
            for problem in problems:
                print("    " + str(problem)[:400])
    print(f"RESULT js-scopes: cases={len(cases)} failed={failed} " + " ".join(f"{k}={v}" for k, v in sorted(total.items())))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
