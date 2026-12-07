"""The cfg rules that follow CPython's bytecode (python-property-graph-spec.md §17), with fixed expectations:
the with that swallows, implicit exception edges, constant conditions, unreachable statements, maybe_unbound.

Statements are named by their line (``def`` is line 1); E / X / R = entry, exit, exit by an exception."""
from collections import defaultdict

import pytest

from orionparser.graph import model as M
from orionparser.graph.py_builder import build_py_graph


def cfg(source, name="f"):
    g = build_py_graph(source)
    func = next(n for n, d in g.nodes(data=True) if d.get("qualname") == name and d["kind"] in ("Func", "Type"))
    roles = {e.get("role"): v for _, v, e in g.out_edges(func, data=True) if e["layer"] == M.AST}
    entry, exit_, raise_exit = roles["entry"], roles["exit"], roles["raise"]

    def label(n):
        d = g.nodes[n]
        if d["kind"] == "With" and d.get("part") == "exit":
            return "W"                       # an __exit__ (the statement's end; copies by way out)
        return {entry: "E", exit_: "X", raise_exit: "R"}.get(n, str(d["line"]))
    edges = defaultdict(set)
    seen = {entry, exit_, raise_exit}
    stack = list(seen)
    while stack:
        u = stack.pop()
        for _, v, d in g.out_edges(u, data=True):
            if d["layer"] == M.CFG:
                edges[(label(u), label(v))].add((d["branch"], bool(d.get("exc")), bool(d.get("implicit"))))
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        for v, _, d in g.in_edges(u, data=True):
            if d["layer"] == M.CFG and v not in seen:
                seen.add(v)
                stack.append(v)
    return g, edges, label


def test_with_swallow_edge_goes_after_the_with():
    g, edges, _ = cfg("def f(cm):\n    with cm:\n        a()\n    b()\n")
    assert ("raise", True, True) in edges[("3", "W")]                      # a() raises into __exit__
    assert ("suppress", False, False) in edges[("W", "4")]                 # __exit__ swallowed: on after the with
    assert ("raise", True, False) in edges[("W", "R")]                     # or re-raised
    assert ("flow", False, False) in edges[("W", "4")]                     # the normal way out


def test_return_in_with_does_not_reach_after_the_with_but_a_swallowed_exception_does():
    g, edges, _ = cfg("def f(cm):\n    with cm:\n        return g()\n    after()\n")
    assert edges[("W", "4")] == {("suppress", False, False)}               # only a swallowed exception gets there
    assert ("return", False, False) in edges[("W", "X")]


def test_implicit_exception_edges_only_from_statements_that_can_raise():
    g, edges, _ = cfg("def f(x, y):\n    z = 1\n    w = x\n    v = x + y\n    return z\n")
    assert ("2", "R") not in edges and ("3", "R") not in edges and ("5", "R") not in edges
    assert edges[("4", "R")] == {("raise", True, True)}


def test_try_body_statements_that_cannot_raise_have_no_except_edge():
    g, edges, _ = cfg("def f(a):\n    try:\n        x = 1\n        a()\n    except E:\n        pass\n")
    assert ("3", "5") not in edges
    assert ("except", True, True) in edges[("4", "5")]


def test_constant_conditions_are_folded():
    g, edges, label = cfg("def f():\n    if 0:\n        a()\n    while True:\n        b()\n    c()\n")
    assert ("2", "3") not in edges and ("2", "4") in edges
    assert ("4", "6") not in edges and ("4", "5") in edges and ("5", "4") in edges
    unreachable = {g.nodes[n]["line"] for n, d in g.nodes(data=True) if d.get("reachable") is False}
    assert unreachable == {3, 6}


def test_statements_after_return_are_unreachable_and_have_no_edges():
    g, edges, _ = cfg("def f(a):\n    return a\n    a.b()\n")
    node = next(n for n, d in g.nodes(data=True) if d.get("line") == 3 and d["kind"] == "Call")
    assert g.nodes[node].get("reachable") is False
    assert not [e for e in g.out_edges(node, data=True) if e[2]["layer"] == M.CFG]
    assert not [e for e in g.in_edges(node, data=True) if e[2]["layer"] == M.CFG]


def test_handler_kept_when_nothing_raises_into_it():
    g, edges, _ = cfg("def f():\n    try:\n        x = 1\n    except E:\n        y = 2\n    return 0\n")
    assert ("4", "5") in edges and not any(k[1] == "4" for k in edges)


@pytest.mark.parametrize("source, expected", [
    ("def f(c):\n    if c:\n        x = 1\n    return x\n", {(4, "x")}),
    ("def f(c):\n    x = 1\n    return x\n", set()),
    ("def f(c):\n    x = 1\n    del x\n    return x\n", {(4, "x")}),
    ("def f(c):\n    if c:\n        x = 1\n    print(x)\n    return x\n", {(4, "x")}),   # the second read is safe
    ("def f(c):\n    try:\n        x = 1\n        c()\n    except E:\n        return x\n", {(6, "x")}),
])
def test_maybe_unbound_reads(source, expected):
    g = build_py_graph(source)
    got = {(d["line"], d["name"]) for _, d in g.nodes(data=True) if d.get("maybe_unbound")}
    assert got == expected


def test_del_of_a_bound_local_cannot_raise():
    g, edges, _ = cfg("def f(x):\n    y = x\n    del y\n    return x\n")
    assert ("3", "R") not in edges


def test_no_code_statements_and_markers():
    g = build_py_graph('def f(x):\n    """doc"""\n    global G\n    try:\n        G = x\n    finally:\n        pass\n')
    no_code = {(d["line"], d["kind"]) for _, d in g.nodes(data=True) if d.get("no_code")}
    assert (2, "Str") in no_code and (3, "Stmt") in no_code


def test_except_star_reraises_an_exception_of_its_body():
    src = ("def f():\n    try:\n        raise ExceptionGroup('g', [ValueError()])\n    except* ValueError:\n"
           "        a()\n    b()\n")
    g, edges, _ = cfg(src)
    assert ("5", "6") in edges and all(not exc for _, exc, _ in edges[("5", "6")])   # only the normal end
    assert ("4", "6") not in edges          # the first clause not matching re-raises the whole group


def _write_sites(g, name, role=None):
    """(line, kind, access) of the ref in-edges of the Vars named ``name`` (§17.7)."""
    out = set()
    for v, d in g.nodes(data=True):
        if d["kind"] == "Var" and d["name"] == name and (role is None or d.get("role") == role):
            for u, _, e in g.in_edges(v, data=True):
                if e["layer"] == M.REF and g.nodes[u]["kind"] != "Var":
                    out.add((g.nodes[u]["line"], g.nodes[u]["kind"], e["access"]))
    return out


def test_def_class_import_and_type_alias_bind_their_var():
    g = build_py_graph("import os\nfrom a import b as c\ndef f():\n    pass\nclass K:\n    pass\ntype T = int\n"
                       "def g():\n    import json\n    return json\n")
    assert (1, "Import", "bind") in _write_sites(g, "os")
    assert (2, "Import", "bind") in _write_sites(g, "c")
    assert (3, "Func", "bind") in _write_sites(g, "f")
    assert (5, "Type", "bind") in _write_sites(g, "K")
    assert (7, "Type", "bind") in _write_sites(g, "T")
    assert (9, "Import", "bind") in _write_sites(g, "json")      # a local of g


def test_attribute_written_from_outside_a_method_may_write_every_attr_var_of_that_name():
    src = ("class A:\n    def __init__(self):\n        self.v = 1\nclass B:\n    def __init__(self):\n"
           "        self.v = 2\n        self.w = 3\ndef f(o):\n    o.v = 4\n    del o.w\n    o.u = 5\n")
    g = build_py_graph(src)
    sites = _write_sites(g, "v", role="attr")
    assert {(3, "Ope", "write"), (6, "Ope", "write"), (9, "Ope", "maybe-write")} <= sites
    targets = {g.nodes[v]["scope"] for u, v, e in g.edges(data=True)
               if e["layer"] == M.REF and e.get("access") == "maybe-write" and g.nodes[u]["line"] == 9}
    assert targets == {"A#1", "B#1"}          # the instance attribute v of both classes
    assert (10, "Ope", "maybe-del") in _write_sites(g, "w", role="attr")
    assert not _write_sites(g, "u", role="attr")          # no class has an attribute u: no Var, no edge
