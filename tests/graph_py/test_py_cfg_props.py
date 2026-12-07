"""cfg / dfg properties decided by hand (the independent audit of 6870c07: 20 functions, 88 properties).

Statements are named by their line (``def`` is line 1); E = function entry, X = function exit, R = the exit by an
exception (``Exit(how=raise)``, spec §17).

Changed after CPython's bytecode became the second oracle (check_py_cfg_bytecode.py, spec §17; the dis output is in
the spec): ``match`` tries its cases in turn (``match_cases``: the subject goes to the first case, a failed case to
the next, not the subject to every case; ``match_no_default``: the last case's failure leaves the ``match``), an
uncaught ``raise`` leaves by R (``raise_uncaught``), and ``x = 2`` (LOAD_CONST / STORE_FAST) cannot raise, so the
definition before it cannot reach the handler (``dfg_try``).
  edge a b [branch]   a direct cfg edge from a node of line a to a node of line b (with that branch)
  noedge a b          no such edge
  reach a b           a node of line b is reachable from a node of line a — over the actual nodes, so
                      the cfg-only copies (finally bodies, the per-way-out ``__exit__`` of a with) are
                      their own nodes: a ``return`` inside ``with`` reaches its own ``__exit__`` copy and
                      the function exit, not the code after the ``with``
  noreach a b         not reachable
  dfg a b var         a definition at line a reaches the use at line b
  nodfg a b var       it does not
"""
from collections import defaultdict

import pytest

from orionparser.graph import model as M
from orionparser.graph.py_builder import build_py_graph

CASES = [
("try_finally_return", """def f(x):
    try:
        return g(x)
    finally:
        cleanup()
    after()
""", ["reach 3 5", "noedge 3 X", "reach 5 X", "noreach E 6", "edge 2 3"]),
("loop_else_break", """def f(xs):
    for x in xs:
        if x:
            break
    else:
        nobreak()
    done()
""", ["reach 2 6", "noreach 4 6", "reach 4 7", "edge 4 7", "reach 6 7", "edge 2 3 true"]),
("while_continue", """def f(n):
    while n:
        n -= 1
        if n == 3:
            continue
        work(n)
    return n
""", ["edge 5 2", "noedge 5 6", "edge 6 2", "reach 2 7", "edge 2 7 false"]),
("with_return", """def f(p):
    with open(p) as h:
        if h:
            return 1
        x = 2
    return 3
""", ["noedge 4 X", "reach 4 X", "reach 5 6", "noreach 4 6"]),
("match_cases", """def f(v):
    match v:
        case 1:
            a()
        case [x, *_]:
            b(x)
        case _:
            c()
    d()
""", ["edge 2 3 case", "edge 3 5 false", "edge 5 7 false", "noedge 2 9", "reach 4 9", "reach 6 9", "reach 8 9"]),
("match_no_default", """def f(v):
    match v:
        case 1:
            a()
    d()
""", ["edge 3 5 false", "reach 4 5"]),
("nested_try_except", """def f():
    try:
        try:
            a()
        except KeyError:
            b()
        c()
    except ValueError:
        d()
    e()
""", ["edge 4 5 except", "reach 4 8", "reach 6 7", "reach 9 10", "reach 7 10"]),
("try_else_finally", """def f():
    try:
        a()
    except E:
        b()
    else:
        c()
    finally:
        d()
    e()
""", ["reach 3 7", "noreach 5 7", "reach 5 9", "reach 7 9", "reach 9 10"]),
("break_in_finally_loop", """def f(xs):
    for x in xs:
        try:
            break
        finally:
            fin()
    after()
""", ["noedge 4 7", "reach 4 6", "reach 6 7"]),
("continue_through_finally", """def f(xs):
    for x in xs:
        try:
            continue
        finally:
            fin()
        unreachable()
""", ["reach 4 6", "noreach 4 7", "reach 6 2"]),
("raise_in_try", """def f():
    try:
        raise ValueError
    except ValueError:
        h()
    k()
""", ["edge 3 4", "reach 3 5", "reach 5 6"]),
("raise_uncaught", """def f():
    raise ValueError
    after()
""", ["edge 2 R raise", "noreach E 3"]),
("return_in_loop_else", """def f(xs):
    while xs:
        xs.pop()
    else:
        return 1
    return 2
""", ["reach 2 5", "noreach 5 6", "edge 5 X"]),
("elif_chain", """def f(a):
    if a == 1:
        x = 1
    elif a == 2:
        x = 2
    else:
        x = 3
    return x
""", ["edge 2 3 true", "edge 2 4 false", "edge 4 5 true", "edge 4 7 false", "reach 3 8", "noreach 3 5",
      "dfg 3 8 x", "dfg 5 8 x", "dfg 7 8 x"]),
("nested_loops_break", """def f(m):
    for row in m:
        for v in row:
            if v:
                break
        after_inner()
    after_outer()
""", ["reach 5 6", "noedge 5 7", "reach 6 2"]),
("dfg_kill", """def f(a):
    x = 1
    x = 2
    return x
""", ["dfg 3 4 x", "nodfg 2 4 x"]),
("dfg_loop", """def f(xs):
    t = 0
    for v in xs:
        t = t + v
    return t
""", ["dfg 2 4 t", "dfg 4 4 t", "dfg 2 5 t", "dfg 4 5 t", "dfg 3 4 v"]),
("dfg_try", """def f():
    x = 1
    try:
        x = 2
        g()
    except E:
        return x
    return x
""", ["nodfg 2 7 x", "dfg 4 7 x", "dfg 4 8 x", "nodfg 2 8 x"]),
("dfg_with_except_as", """def f(p):
    with open(p) as h:
        d = h.read()
    try:
        g(d)
    except E as e:
        log(e)
    return d
""", ["dfg 2 3 h", "dfg 3 5 d", "dfg 6 7 e", "dfg 3 8 d"]),
("dfg_walrus_comp_partial", """def f(xs):
    if (n := len(xs)) > 1:
        ys = [y for y in xs]
        ys.extra = n
    return n, ys
""", ["dfg 2 4 n", "dfg 2 5 n", "dfg 3 5 ys", "dfg 3 4 ys", "dfg 4 5 ys"]),
("assert_and_or", """def f(a, b):
    assert a or b
    return a and b
""", ["edge E 2", "edge 2 3", "reach 2 X"]),
]


def func_cfg(g, name):
    func = next(n for n, d in g.nodes(data=True) if d["kind"] == "Func" and d.get("qualname") == name)
    entry = exit_ = None
    for _, v, d in g.out_edges(func, data=True):
        if d["layer"] == M.AST and d["role"] == "entry":
            entry = v
        if d["layer"] == M.AST and d["role"] == "exit":
            exit_ = v
    succ = defaultdict(set)
    edges = set()
    seen = {entry}
    stack = [entry]
    while stack:
        u = stack.pop()
        for _, v, d in g.out_edges(u, data=True):
            if d["layer"] != M.CFG:
                continue
            edges.add((u, v, d.get("branch")))
            succ[u].add(v)
            if v not in seen:
                seen.add(v)
                stack.append(v)

    def label(n):
        if n == entry:
            return "E"
        if n == exit_:
            return "X"
        if g.nodes[n]["kind"] == "Exit" and g.nodes[n].get("how") == "raise":
            return "R"
        return str(g.nodes[n]["line"])
    by_label = defaultdict(set)
    for n in seen:
        by_label[label(n)].add(n)
    return edges, succ, by_label, label


def reachable(succ, starts, targets):
    seen = set()
    stack = [v for s in starts for v in succ.get(s, ())]
    while stack:
        u = stack.pop()
        if u in targets:
            return True
        if u in seen:
            continue
        seen.add(u)
        stack.extend(succ.get(u, ()))
    return False


def dfg_pairs(g):
    return {(str(g.nodes[u]["line"]), str(g.nodes[v]["line"]), str(d.get("var")).rsplit(":", 1)[-1])
            for u, v, d in g.edges(data=True) if d["layer"] == M.DFG}


@pytest.mark.parametrize("name, source, props", CASES, ids=[c[0] for c in CASES])
def test_properties(name, source, props):
    g = build_py_graph(source)
    edges, succ, by_label, label = func_cfg(g, "f")
    pairs = dfg_pairs(g)
    failed = []
    for prop in props:
        kind, *args = prop.split()
        if kind == "edge":
            branch = args[2] if len(args) > 2 else None
            good = any(label(u) == args[0] and label(v) == args[1] and (branch is None or b == branch)
                       for u, v, b in edges)
        elif kind == "noedge":
            good = not any(label(u) == args[0] and label(v) == args[1] for u, v, _ in edges)
        elif kind == "reach":
            good = reachable(succ, by_label.get(args[0], ()), by_label.get(args[1], set()))
        elif kind == "noreach":
            good = not reachable(succ, by_label.get(args[0], ()), by_label.get(args[1], set()))
        elif kind == "dfg":
            good = tuple(args) in pairs
        elif kind == "nodfg":
            good = tuple(args) not in pairs
        else:
            raise ValueError(prop)
        if not good:
            failed.append(prop)
    assert not failed, (failed, sorted((label(u), label(v), b) for u, v, b in edges), sorted(pairs))


def test_all_88_properties_are_here():
    assert sum(len(props) for _, _, props in CASES) == 88


# audit M8: an exception leaves a statement before its binding
M8 = [
    ("assign", "def f():\n    x = 1\n    try:\n        x = h()\n    except E:\n        return x\n",
     ["dfg 2 6 x", "nodfg 4 6 x"]),
    ("augassign", "def f():\n    x = 1\n    try:\n        x += h()\n    except E:\n        return x\n",
     ["dfg 2 6 x", "nodfg 4 6 x"]),
    ("for target", "def f(xs):\n    v = 0\n    try:\n        for v in xs:\n            pass\n    except E:\n        return v\n",
     ["dfg 2 7 v", "dfg 4 7 v"]),
    ("with as", "def f():\n    h = None\n    try:\n        with g() as h:\n            pass\n    except E:\n        return h\n",
     ["dfg 2 7 h", "dfg 4 7 h"]),
    ("walrus binds mid-statement", "def f():\n    n = 0\n    try:\n        if (n := g()) and h():\n            pass\n    except E:\n        return n\n",
     ["dfg 2 7 n", "dfg 4 7 n"]),
]


@pytest.mark.parametrize("name, source, props", M8, ids=[c[0] for c in M8])
def test_exception_edges_carry_the_state_before_the_binding(name, source, props):
    test_properties(name, source, props)
