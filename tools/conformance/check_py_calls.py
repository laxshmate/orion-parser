"""Check the caller / callee relations Orion *reports* for Python against CPython's ``ast`` (spec §14.1).

    python tools/conformance/check_py_calls.py                     # the Python files under tests/
    python tools/conformance/check_py_calls.py --stdlib 400        # plus that many files of the standard library
    python tools/conformance/check_py_calls.py --file PATH ... [--show N] [--json out.json]

check_py_graph / check_py_calls_runtime read the *graph*, check_py_lists compares the rows of ``list --kind
calls``; none of them reads a call tree or the callers / callees columns.  This one does:

  calltree  ``graph --kind calltree``: the whole file, and every def at depth 2/2 and 1/1.  The weight of an edge
            S -> T (``×N``) is the number of ``ast.Call`` nodes written in the scope S (py_ast_oracle: who
            evaluates the call) that call T; at depth 1/1 every callee and caller of the centre is there
  list      ``list --kind functions / classes``: callers / callees = the distinct scopes of the direct calls
  analyze   call_tree.calls: (caller, spelling) of every call (the names of check_py_analyze_migration.Facts)
  resolve   the callee of a call that the source alone decides -- ``f()`` of a def whose name is bound nowhere
            else in the module, ``self.m()`` of a method of a class without bases and not subclassed in the module,
            whose name is not assigned -- is that def

*Which* def a call reaches is otherwise read from the graph's call layer (check_py_calls_runtime judges it).

A special method an operator, ``with`` or ``for`` calls implicitly (candidate edges from nodes that are no Call,
spec §13) is no ``ast.Call``.  The call tree draws such a call when it walks to the *callers* of the method but not
when it walks to the callees of the function that holds the operator; these edges are counted apart
(``implicit``), not as differences.

Known and not fixed (graph builder): in a method whose ``self`` is positional-only, ``self.m()`` is left
unresolved; counted as ``known_posonly_self``, and reported as ``known but gone`` once it resolves.
Exit code 1 on any difference.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import sys
import sysconfig
import warnings

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(HERE))

import check_py_analyze_migration as migration      # noqa: E402
import py_ast_oracle                                 # noqa: E402
from orionparser.graph import py_model as P          # noqa: E402
from orionparser.graph import model as M             # noqa: E402
from orionparser.graph.py_builder import build_py_graph       # noqa: E402
from orionparser.graph.py_legacy import LegacyIndex, call_tree   # noqa: E402
from orionparser.graph.py_lists import build_py_rows          # noqa: E402
from orionparser.graph.py_views import ViewError, _Index, _calltree    # noqa: E402


def files_of(args):
    if args.file:
        return [Path(f) for f in args.file]
    found = sorted(p for p in (REPO / "tests").rglob("*.py")
                   if "__pycache__" not in p.parts and "real_world_repos" not in p.parts)
    if args.stdlib:
        stdlib = Path(sysconfig.get_paths()["stdlib"])
        every = sorted(p for p in stdlib.rglob("*.py")
                       if "site-packages" not in p.parts and "__pycache__" not in p.parts)
        found += sorted(random.Random(1).sample(every, min(args.stdlib, len(every))))
    return found


def ast_calls(source):
    """{(line, col, end line, end col): scope key} of every call, the scope that evaluates it (py_ast_oracle)."""
    records = {}
    keep = py_ast_oracle.Collector.new_scope

    def new_scope(self, node, parent):
        record = keep(self, node, parent)
        records[id(record)] = record
        return record

    py_ast_oracle.Collector.new_scope = new_scope
    try:
        py_ast_oracle.oracle_for_source(source)
    finally:
        py_ast_oracle.Collector.new_scope = keep
    lines = source.split("\n")

    def chars(line, col):
        return len(lines[line - 1].encode("utf-8")[:col].decode("utf-8", "replace"))

    found = {}
    for record in records.values():
        if record["kind"] not in ("module", "def", "async def", "lambda", "class"):
            continue
        for line, col, end_line, end_col, _ in record["calls"]:
            # (the graph counts columns from 1; an end column is the one after the last character)
            found[(line, chars(line, col) + 1, -end_line, chars(-end_line, -end_col))] = record["key"]
    return found


def decided(tree):
    """{(line of the call, spelled callee): (line of the def, whether ``self`` is positional-only)} of the calls the
    source alone decides."""
    bound, assigned_attributes, defs, star = Counter(), set(), defaultdict(list), False
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bound[node.id] += 1
        elif isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            assigned_attributes.add(node.attr)
        elif isinstance(node, ast.arg):
            bound[node.arg] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound[node.name] += 1
        elif isinstance(node, ast.alias):
            star |= node.name == "*"
            bound[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            bound[node.name] += 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound[node.rest] += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bound[name] += 1
    out = {}

    def plain(function):
        return isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) and not function.decorator_list

    def calls_in(node, without=None):
        """The calls below ``node``, leaving out nested functions that rebind the name ``without``."""
        stack = [node]
        while stack:
            current = stack.pop()
            if current is not node and isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and \
                    without in (a.arg for a in ast.walk(current.args) if isinstance(a, ast.arg)):
                continue
            if isinstance(current, ast.Call):
                yield current
            stack.extend(ast.iter_child_nodes(current))

    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))]:
        for function in scope.body:            # a def of the module, or a local def of a function
            if plain(function) and bound[function.name] == 1 and not star:
                for call in calls_in(scope):
                    if isinstance(call.func, ast.Name) and call.func.id == function.name:
                        out[(call.lineno, call.func.id)] = (function.lineno, False)
    bases = {n.attr if isinstance(n, ast.Attribute) else getattr(n, "id", None)
             for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for b in c.bases for n in ast.walk(b)}
    for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
        if cls.bases or cls.keywords or cls.decorator_list or cls.name in bases:     # (a subclass may override)
            continue
        methods = Counter(n.name for n in cls.body if hasattr(n, "name"))
        own = {n.name: n for n in cls.body if plain(n) and methods[n.name] == 1 and n.name not in assigned_attributes}
        for method in own.values():
            args = [*method.args.posonlyargs, *method.args.args]
            if not args or args[0].arg != "self" or any(isinstance(n, ast.Name) and n.id == "self" and
                                                        not isinstance(n.ctx, ast.Load) for n in ast.walk(method)):
                continue
            for call in calls_in(method, without="self"):
                func = call.func
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "self" \
                        and func.attr in own:
                    out[(call.lineno, f"self.{func.attr}")] = (own[func.attr].lineno, bool(method.args.posonlyargs))
    return out


def check_file(path):
    """{"differences": [...], counts} of one file, or {"excluded": why}."""
    from orionparser.languages.python.source import read_source
    try:
        source = read_source(path)[0]
        tree = ast.parse(source)
        oracle = ast_calls(source)
        facts = migration.Facts(source, path)
    except (SyntaxError, UnicodeDecodeError, LookupError, ValueError, RecursionError) as error:
        return {"excluded": f"{type(error).__name__}: {error}"[:120]}
    g = build_py_graph(path)
    ix = _Index(g)
    nodes = g.nodes
    differences = []
    keys = {d["scope_key"]: n for n, d in nodes(data=True) if d.get("scope_key") and not d.get("copy_of")
            and (d["kind"] in (M.FILE, M.FUNC) or d["kind"] == M.TYPE)}
    expected, direct = Counter(), defaultdict(set)          # (scope node, target) -> calls written
    seen = set()
    must = decided(tree)
    posonly = 0
    for call, data in nodes(data=True):
        if data["kind"] != M.CALL or data.get("copy_of"):
            continue
        place = (data["line"], data["col"], data["end_line"], data["end_col"])
        if place not in oracle:
            continue
        seen.add(place)
        scope = keys.get(oracle[place])
        if scope is None:
            differences.append(f"calltree: no scope node for {oracle[place]} (call at line {data['line']})")
            continue
        edges = ix.out.get((call, M.CALL_LAYER), [])
        targets = [(t, e) for t, e in edges if e.get("via") != "argument"]
        if not edges and data.get("resolved") == P.R_BUILTIN:
            targets = [(f"builtin:{data.get('callee_name') or data.get('callee')}", {"certainty": M.CERTAIN})]
        for target, edge in targets:
            expected[(scope, target)] += 1
            if not str(target).startswith("builtin:") and edge.get("certainty") == M.CERTAIN \
                    and nodes[target]["kind"] in (M.FUNC, M.TYPE):
                direct[scope].add(target)
        line, known = must.get((data["line"], data.get("callee")), (None, False))
        if line is not None:
            reached = sorted({nodes[t]["line"] if not str(t).startswith("builtin:") else str(t)
                              for t, _ in targets}, key=str)
            # (a def's line is that of its first decorator for the graph and of ``def`` for ast: no decorators here)
            if known:                  # KNOWN: py_builder leaves ``self.m()`` unresolved after ``def f(self, /)``
                if reached != [line]:
                    posonly += 1
                else:
                    differences.append(f"known but gone: line {data['line']} {data.get('callee')}() is resolved")
            elif reached != [line]:
                differences.append(f"resolve: line {data['line']} {data.get('callee')}() reaches {reached}, "
                                   f"the source says the def of line {line}")
    implicit = Counter()
    owner = ix.owner
    for node, data in nodes(data=True):
        if data["kind"] == M.CALL or data.get("copy_of"):
            continue
        for target, edge in ix.out.get((node, M.CALL_LAYER), []):
            if edge.get("via") == "implicit" and owner.get(node) is not None:
                implicit[(owner[node], target)] += 1
    drawn = set()
    for place in set(oracle) - seen:
        differences.append(f"calltree: no Call node for the call at line {place[0]}")

    def name(node):
        return str(node) if str(node).startswith("builtin:") else f"{ix.name_of(node)}:{nodes[node]['line']}"

    def weights(view, label):
        got = {(e["from"], e["to"]): e["weight"] for e in view["edges"]}
        for key, weight in got.items():
            if key in implicit and weight == expected.get(key, 0) + implicit[key]:
                drawn.add(key)
            elif expected.get(key, 0) != weight:
                differences.append(f"calltree {label}: {name(key[0])} -> {name(key[1])} weight {weight}, "
                                   f"written {expected.get(key, 0)}")
            text = next(e["label"] for e in view["edges"] if (e["from"], e["to"]) == key)
            if (weight > 1) != (f"×{weight}" in text):
                differences.append(f"calltree {label}: label {text!r} for weight {weight}")
        return got

    weights(_calltree(ix, None), "(file)")
    definitions = [n for n, d in nodes(data=True) if d["kind"] == M.FUNC and not d.get("is_lambda")
                   and not d.get("copy_of") and d.get("scope_key")]
    into = defaultdict(set)
    for source_node, target in expected:
        into[target].add(source_node)
    out_of = defaultdict(set)
    for source_node, target in expected:
        out_of[source_node].add(target)
    for func in definitions:
        key = nodes[func]["scope_key"]
        try:
            weights(_calltree(ix, key), f"{key} depth 2")
            near = weights(_calltree(ix, key, depth=1, caller_depth=1), f"{key} depth 1")
        except ViewError as error:
            differences.append(f"calltree {key}: {error}")
            continue
        wanted = {(func, t) for t in out_of[func]} | {(s, func) for s in into[func]}
        if wanted != {k for k in near if k in expected or k not in implicit}:
            differences.append(f"calltree {key} depth 1: missing {[(name(a), name(b)) for a, b in wanted - set(near)]},"
                               f" extra {[(name(a), name(b)) for a, b in set(near) - wanted - set(implicit)]}")

    callers = defaultdict(set)
    for scope, targets in direct.items():
        for target in targets:
            callers[target].add(scope)
    for kind in ("functions", "classes"):
        want = Counter()
        for n, d in nodes(data=True):
            if d.get("copy_of") or d.get("scope_key") is None:
                continue
            if kind == "functions" and d["kind"] == M.FUNC and not d.get("is_lambda"):
                want[(d["qualname"], d["line"], len(callers.get(n, ())), len(direct.get(n, ())))] += 1
            elif kind == "classes" and d["kind"] == M.TYPE and d.get("category") == "class":
                want[(d["qualname"], d["line"], len(callers.get(n, ())), None)] += 1
        got = Counter((r["qualname"], r["line"], r["callers"], r["callees"]) for r in build_py_rows(g, kind))
        if want != got:
            differences.append(f"list {kind}: (name, line, callers, callees) written {sorted(want - got, key=str)[:4]}"
                               f", listed {sorted(got - want, key=str)[:4]}")

    written = Counter(tuple(c) for c in facts.calls)
    legacy = LegacyIndex(g)
    reported = Counter()
    for file in (n for n, d in nodes(data=True) if d["kind"] == M.FILE):
        reported.update(tuple(c) for c in call_tree(legacy, file)["calls"])
    if written != reported:
        differences.append(f"analyze: written {sorted(written - reported)[:4]}, reported "
                           f"{sorted(reported - written)[:4]}")
    return {"differences": differences, "calls": len(oracle), "edges": len(expected), "defs": len(definitions),
            "decided": len(must), "implicit": len(drawn),
            "known_posonly_self": posonly}


def main(argv=None):
    warnings.simplefilter("ignore", SyntaxWarning)
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("--stdlib", type=int, default=0, help="also this many files of the standard library")
    cli.add_argument("--file", action="append", help="check these files only")
    cli.add_argument("--show", type=int, default=5, help="differences shown per file")
    cli.add_argument("--json", help="write {file: result} here; a file that is there is resumed")
    args = cli.parse_args(argv)
    report = json.loads(Path(args.json).read_text(encoding="utf-8")) if args.json and Path(args.json).exists() else {}
    for path in files_of(args):
        key = str(path)
        if key not in report:
            try:
                report[key] = check_file(path)
            except Exception as error:
                report[key] = {"differences": [f"failed: {type(error).__name__}: {str(error)[:200]}"]}
            if args.json:
                Path(args.json).write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        result = report[key]
        if result.get("differences"):
            print(f"{path}: {len(result['differences'])} differences")
            for line in result["differences"][:args.show]:
                print("    " + line)
    total = Counter()
    for result in report.values():
        total["files"] += 1
        total["excluded"] += "excluded" in result
        total["differing"] += bool(result.get("differences"))
        total["differences"] += len(result.get("differences", ()))
        for what in ("calls", "edges", "defs", "decided", "implicit", "known_posonly_self"):
            total[what] += result.get(what, 0)
    print(f"total: {dict(total)}")
    return 1 if total["differing"] else 0


if __name__ == "__main__":
    sys.exit(main())
