"""Python property graph (docs/specs/python-property-graph-spec.md §3, §4): one construct per test."""
from __future__ import annotations

import json
from pathlib import Path
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.py_builder import build_py_graph, validate_py_graph


def graph(source):
    g = build_py_graph(textwrap.dedent(source).lstrip("\n"), path="m.py")
    assert validate_py_graph(g) == []
    assert g.graph["parse_errors"] == []
    return g


def nodes(g, **attrs):
    return [(n, d) for n, d in g.nodes(data=True) if all(d.get(k) == v for k, v in attrs.items())]


def one(g, **attrs):
    found = nodes(g, **attrs)
    assert len(found) == 1, (attrs, found)
    return found[0]


def out(g, node, layer, **attrs):
    return [(v, d) for _, v, d in g.out_edges(node, data=True)
            if d["layer"] == layer and all(d.get(k) == val for k, val in attrs.items())]


def into(g, node, layer, **attrs):
    return [(u, d) for u, _, d in g.in_edges(node, data=True)
            if d["layer"] == layer and all(d.get(k) == val for k, val in attrs.items())]


def var(g, scope, name):
    return one(g, kind=M.VAR, scope=scope, name=name)


def call(g, callee):
    return one(g, kind=M.CALL, callee=callee)


def targets(g, node, **attrs):
    return {(g.nodes[v].get("qualname") or g.nodes[v]["name"], d["certainty"])
            for v, d in out(g, node, M.CALL_LAYER, **attrs)}


# -- scopes ---------------------------------------------------------------------------------------------
def test_function_async_lambda_and_decorator():
    g = graph('''
        def deco(f):
            return f

        @deco
        def plain(a, b=1, *args, c, **kw):
            """First line.

            More."""
            return a

        async def run(x):
            await x

        square = lambda v: v * v
    ''')
    _, plain = one(g, kind=M.FUNC, name="plain")
    assert (plain["line"], plain["col"], plain["is_async"], plain["is_lambda"]) == (5, 1, False, False)
    assert plain["decorators"] == ["deco"] and plain["doc"] == "First line."
    assert plain["qualname"] == "plain" and plain["scope_key"] == "plain#1"
    _, run = one(g, kind=M.FUNC, name="run")
    assert run["is_async"] and one(g, kind=M.JUMP, type="await")[1]["line"] == 12
    lam_id, lam = one(g, kind=M.FUNC, is_lambda=True)
    assert (lam["qualname"], lam["line"], lam["col"]) == ("<lambda>", 14, 10)
    plain_id = one(g, kind=M.FUNC, name="plain")[0]
    deco_id = one(g, kind=M.FUNC, name="deco")[0]
    assert out(g, plain_id, M.TYPE_LAYER, relation="decorated-by")[0][0] == deco_id
    kinds = {g.nodes[v]["name"]: g.nodes[v]["param_kind"] for v, _ in out(g, plain_id, M.AST, role="param")}
    assert kinds == {"a": "normal", "b": "normal", "args": "vararg", "c": "kwonly", "kw": "kwarg"}
    assert var(g, "plain#1", "b")[1]["has_default"]


def test_class_inheritance_methods_and_attributes():
    g = graph('''
        class Base:
            kind = "base"

            def __init__(self, x):
                self.x = x

            def show(self):
                return self.x

        class Child(Base, metaclass=type):
            def show(self):
                return super().show()
    ''')
    base_id, base = one(g, kind=M.TYPE, name="Base")
    child_id, child = one(g, kind=M.TYPE, name="Child")
    assert child["bases"] == ["Base"] and child["keywords"] == ["metaclass=type"]
    assert out(g, child_id, M.TYPE_LAYER, relation="inherits")[0][0] == base_id
    method_id, method = one(g, kind=M.FUNC, qualname="Child.show")
    assert method["is_method"]
    assert var(g, "Base#1", "kind")[1]["role"] == "classvar"
    attr_id, attr = one(g, kind=M.VAR, role="attr", name="x")
    assert attr["scope"] == "Base#1"
    assert {d["access"] for _, d in into(g, attr_id, M.REF)} == {"write", "read"}
    sup = one(g, kind=M.CALL, callee="<expr>", line=12)[0]
    assert g.nodes[sup]["resolved"] == "method"
    assert targets(g, sup) == {("Base.show", "candidate")}


def test_closure_free_and_cell():
    g = graph('''
        def outer(n):
            def inner():
                return n
            return inner
    ''')
    cell_id, cell = var(g, "outer#1", "n")
    free_id, free = var(g, "outer.<locals>.inner#1", "n")
    assert (cell["role"], cell["binding"], cell["flags"]) == ("param", "cell", "param")
    assert (free["role"], free["binding"], free["flags"]) == ("free", "free", "use")
    assert out(g, free_id, M.REF, access="closure")[0][0] == cell_id


def test_global_and_nonlocal():
    g = graph('''
        counter = 0

        def bump():
            global counter
            counter += 1

        def make():
            total = 0
            def add():
                nonlocal total
                total = total + 1
            return add
    ''')
    assert var(g, "bump#1", "counter")[1]["binding"] == "global-explicit"
    assert var(g, "<module>#1", "counter")[1]["binding"] == "global-explicit"
    assert var(g, "make.<locals>.add#1", "total")[1]["flags"] == "def_local+nonlocal+use"
    assert var(g, "make#1", "total")[1]["binding"] == "cell"
    # the write in bump() refers to the module's Var
    write = one(g, kind=M.USE, name="counter", access="readwrite")[0]
    assert out(g, write, M.REF)[0][0] == var(g, "<module>#1", "counter")[0]


def test_comprehensions_four_kinds_and_nesting():
    g = graph('''
        def f(rows):
            a = [x for x in rows if x]
            b = {x for x in rows}
            c = {k: v for k, v in rows}
            d = (y for r in rows for y in r)
            e = [[z for z in r] for r in rows]
    ''')
    comps = {d["qualname"]: d["name"] for _, d in nodes(g, kind=M.OPE, type="Comprehension")}
    assert comps == {"f.<locals>.<listcomp>": "listcomp", "f.<locals>.<setcomp>": "setcomp",
                     "f.<locals>.<dictcomp>": "dictcomp", "f.<locals>.<genexpr>": "genexpr"}
    assert len(nodes(g, kind=M.OPE, type="Comprehension", name="listcomp")) == 3
    # PEP 709: list/set/dict comprehensions are inlined: their names live in f's table
    assert var(g, "f#1", "x")[1]["flags"] == "def_local+use+comp_iter"
    assert var(g, "f.<locals>.<genexpr>#1", ".0")[1]["role"] == "param"
    assert len(nodes(g, kind=M.LOOP, type="comprehension")) == 7
    assert len(nodes(g, kind=M.SEL, type="comp-if")) == 1


def test_walrus_binds_in_the_enclosing_function():
    g = graph('''
        def f(items):
            if (n := len(items)) > 1:
                pass
            return [y for x in items if (y := x)]
    ''')
    assert var(g, "f#1", "n")[1]["flags"] == "def_local"   # written only (CPython: DEF_LOCAL)
    assert var(g, "f#1", "y")[1]["binding"] == "local"
    named = nodes(g, kind=M.OPE, type="NamedExpr")
    assert len(named) == 2


# -- statements and cfg ------------------------------------------------------------------------------------
def cfg_edges(g, scope_name):
    return {(g.nodes[u]["kind"] + ":" + str(g.nodes[u].get("type") or ""),
             g.nodes[v]["kind"] + ":" + str(g.nodes[v].get("type") or ""), d["branch"])
            for u, v, d in g.edges(data=True) if d["layer"] == M.CFG and u.startswith("m.py::" + scope_name)}


def test_if_elif_else():
    g = graph('''
        def f(x):
            if x > 1:
                a = 1
            elif x:
                a = 2
            else:
                a = 3
            return a
    ''')
    ifs = nodes(g, kind=M.SEL, type="if")
    assert sorted(d["is_elif"] for _, d in ifs) == [False, True]
    first = next(n for n, d in ifs if not d["is_elif"])
    second = next(n for n, d in ifs if d["is_elif"])
    branches = {(g.nodes[v]["kind"], d["branch"]) for v, d in out(g, first, M.CFG) if not d.get("exc")}
    assert branches == {(M.OPE, "true"), (M.SEL, "false")}
    assert {d["branch"] for _, d in out(g, second, M.CFG) if not d.get("exc")} == {"true", "false"}
    ret = one(g, kind=M.JUMP, type="return")[0]
    assert len(into(g, ret, M.CFG)) == 3
    assert g.nodes["m.py::f"]["complexity"] == 3


def test_loops_with_else_break_continue():
    g = graph('''
        def f(items):
            for i in items:
                if i:
                    continue
                break
            else:
                pass
            while items:
                items = items[1:]
    ''')
    loop = one(g, kind=M.LOOP, type="for")[0]
    cont = one(g, kind=M.JUMP, type="continue")[0]
    brk = one(g, kind=M.JUMP, type="break")[0]
    assert out(g, cont, M.CFG)[0] == (loop, {"layer": "cfg", "branch": "continue"})
    assert {d["branch"] for _, d in out(g, loop, M.CFG) if not d.get("exc")} == {"true", "else"}
    after = one(g, kind=M.LOOP, type="while")[0]
    assert (brk, "break") in {(u, d["branch"]) for u, d in into(g, after, M.CFG)}
    w = one(g, kind=M.LOOP, type="while")[0]
    assert "loop-back" in {d["branch"] for _, d in into(g, w, M.CFG)}


def test_try_except_else_finally_and_return_through_finally():
    g = graph('''
        def f(x):
            try:
                y = int(x)
                return y
            except ValueError as e:
                y = 0
            except:
                raise
            else:
                y = 1
            finally:
                done = True
            return y
    ''')
    fin = one(g, kind=M.SEL, type="finally", copy_reason=None)[0]
    fin_return = one(g, kind=M.SEL, type="finally", copy_reason="return")[0]
    fin_raise = one(g, kind=M.SEL, type="finally", copy_reason="raise")[0]
    assert g.nodes[fin_return]["copy_of"] == fin and not out(g, fin_return, M.AST)
    ret = nodes(g, kind=M.JUMP, type="return")
    inner_ret = next(n for n, d in ret if d["line"] == 4)
    # the return enters the finally copy laid for returns, which then leaves to the function's exit
    assert (fin_return, "return") in {(v, d["branch"]) for v, d in out(g, inner_ret, M.CFG)}
    done_return = one(g, kind=M.OPE, type="Assign", line=12, copy_reason="return")[0]
    assert {(v, d["branch"]) for v, d in out(g, done_return, M.CFG)} == {("m.py::f#exit", "return")}
    # the normal path through the original finally body goes on to `return y`
    done = one(g, kind=M.OPE, type="Assign", line=12, copy_reason=None)[0]
    last = next(n for n, d in ret if d["line"] == 13)
    assert {(v, d["branch"]) for v, d in out(g, done, M.CFG)} == {(last, "flow")}
    # the bare `raise` in the handler goes through the copy for exceptions
    reraise = one(g, kind=M.JUMP, type="raise")[0]
    assert (fin_raise, "raise") in {(v, d["branch"]) for v, d in out(g, reraise, M.CFG)}
    handlers = nodes(g, kind=M.SEL, type="except")
    assert len(handlers) == 2
    first = next(n for n, d in handlers if d["line"] == 5)
    assert (first, "except") in {(v, d["branch"]) for v, d in out(g, one(g, kind=M.OPE, type="Assign", line=3)[0],
                                                                  M.CFG)}
    assert var(g, "f#1", "e")[1]["flags"] == "def_local"
    assert one(g, kind=M.SEL, type="else")[1]["line"] == 10


def test_with():
    g = graph('''
        def f(path):
            with open(path) as handle, lock:
                return handle.read()
    ''')
    with_id, _ = one(g, kind="With", part="entry")
    exit_id, exit_data = one(g, kind="With", part="exit", copy_of=None)
    assert out(g, with_id, M.AST, role="exit")[0][0] == exit_id and exit_data["line"] == 3
    # the return leaves through its own __exit__ (a cfg-only copy of the exit node, audit L15)
    ret = one(g, kind=M.JUMP, type="return")[0]
    way_out = [v for v, d in out(g, ret, M.CFG) if d["branch"] == "return"]
    assert len(way_out) == 1 and g.nodes[way_out[0]]["copy_of"] == exit_id
    assert g.nodes[way_out[0]]["copy_reason"] == "return"
    assert ("m.py::f#exit", "return") in {(v, d["branch"]) for v, d in out(g, way_out[0], M.CFG)}
    items = out(g, with_id, M.AST, role="item")
    assert len(items) == 2
    target = out(g, with_id, M.AST, role="target")[0][0]
    assert g.nodes[target]["access"] == "write" and g.nodes[target]["name"] == "handle"


def test_match_literal_capture_class_and_guard():
    g = graph('''
        def f(p):
            match p:
                case 0:
                    return "zero"
                case Point(x=0, y=yy) if yy > 0:
                    return yy
                case [first, *rest]:
                    return first
                case _:
                    return None
    ''')
    match_id = one(g, kind=M.SEL, type="match")[0]
    # CPython tries the cases in turn: the subject goes to the first case, a failed case to the next (spec §17)
    cases = [v for v, d in out(g, match_id, M.AST, role="case")]
    assert len(cases) == 4
    assert [v for v, d in out(g, match_id, M.CFG) if d["branch"] == "case"] == [cases[0]]
    for a, b in zip(cases[:-1], cases[1:-1]):
        assert (b, "false") in {(v, d["branch"]) for v, d in out(g, a, M.CFG)}
    assert one(g, kind=M.OPE, type="Pattern", name="class")[1]["line"] == 5
    assert not nodes(g, kind=M.CALL, callee="Point")   # a class pattern is not a call
    assert var(g, "f#1", "yy")[1]["flags"] == "def_local+use"
    assert var(g, "f#1", "rest")[1]["flags"] == "def_local"
    assert var(g, "f#1", "Point")[1]["binding"] == "global-implicit"
    wildcard = next(n for n in cases if g.nodes[n]["irrefutable"])
    assert g.nodes[wildcard]["line"] == 9
    assert len(nodes(g, kind=M.SEL, type="case")) == 4


def test_imports():
    g = graph('''
        import os.path, json as j
        from ..pkg import mod, other as o
        from x import *

        def f():
            os.path.join("a")
            mod.run()
            o()
    ''')
    imports = sorted(((d["module"], tuple(map(tuple, d["names"])), d["level"]) for _, d in nodes(g, kind="Import")),
                     key=repr)
    assert imports == sorted([(None, (("os.path", None), ("json", "j")), 0),
                              ("pkg", (("mod", None), ("other", "o")), 2), ("x", (("*", None),), 0)], key=repr)
    assert var(g, "<module>#1", "os")[1]["flags"] == "import"
    included = {g.nodes[v]["name"] for v, _ in out(g, "m.py::@file", M.INCLUDE)}
    assert included == {"os.path", "json", "..pkg", "x"}
    assert g.nodes[call(g, "os.path.join")[0]]["resolved"] == "imported"
    unresolved = out(g, call(g, "o")[0], M.CALL_LAYER)[0][0]
    assert g.nodes[unresolved]["name"] == "..pkg.other"


# -- expressions ------------------------------------------------------------------------------------------
def test_one_operator_one_node():
    g = graph('''
        a = b + c * 2
    ''')
    opes = nodes(g, kind=M.OPE)
    assert sorted(d["name"] for _, d in opes) == ["*", "+", "="]
    assign = one(g, kind=M.OPE, type="Assign")[0]
    plus = one(g, kind=M.OPE, name="+")[0]
    times = one(g, kind=M.OPE, name="*")[0]
    assert {(g.nodes[v].get("name"), d["role"]) for v, d in out(g, assign, M.AST)} == {("a", "lhs"), ("+", "rhs")}
    assert {(g.nodes[v].get("name") or g.nodes[v].get("raw"), d["role"]) for v, d in out(g, plus, M.AST)} == {
        ("b", "lhs"), ("*", "rhs")}
    assert {(g.nodes[v].get("name") or g.nodes[v].get("raw"), d["role"]) for v, d in out(g, times, M.AST)} == {
        ("c", "lhs"), ("2", "rhs")}
    assert (g.nodes[plus]["col"], g.nodes[times]["col"]) == (5, 9)


def test_reaching_definitions_merge_and_loop():
    g = graph('''
        def f(c):
            x = 1
            if c:
                x = 2
            y = x
            while y:
                y = y - 1
            return y
    ''')
    use_x = one(g, kind=M.USE, name="x", access="read")[0]
    sources = {g.nodes[u]["line"] for u, _ in into(g, use_x, M.DFG)}
    assert sources == {2, 4}
    use_ret = one(g, kind=M.USE, name="y", line=8)[0]
    assert {g.nodes[u]["line"] for u, _ in into(g, use_ret, M.DFG)} == {5, 7}
    loop_read = one(g, kind=M.USE, name="y", line=7, access="read")[0]
    assert {g.nodes[u]["line"] for u, _ in into(g, loop_read, M.DFG)} == {5, 7}
    param = var(g, "f#1", "c")[0]
    assert into(g, one(g, kind=M.USE, name="c")[0], M.DFG)[0][0] == param


def test_attribute_and_subscript_assignment_are_partial():
    g = graph('''
        def f(a, i):
            a = []
            a[i] = 1
            a.size = 2
            return a
    ''')
    use_ret = one(g, kind=M.USE, name="a", line=5)[0]
    sources = {g.nodes[u]["line"] for u, _ in into(g, use_ret, M.DFG)}
    assert sources == {2, 3, 4}          # the partial writes do not kill a = []
    partial = nodes(g, kind=M.USE, name="a", partial=True)
    assert len(partial) == 2


def test_call_resolution_kinds():
    g = graph('''
        import helpers

        def work():
            return 1

        class Thing:
            def __init__(self):
                self.go()

            def go(self):
                pass

        def deco(f):
            def wrapper():
                return f()
            return wrapper

        @deco
        def wrapped():
            pass

        def f(cb, items):
            work()
            Thing()
            helpers.run()
            len(items)
            cb()
            items[0]()
            missing()
            wrapped()
    ''')
    assert g.nodes[call(g, "work")[0]]["resolved"] == "direct"
    assert targets(g, call(g, "work")[0]) == {("work", "direct")}
    thing = call(g, "Thing")[0]
    assert g.nodes[thing]["resolved"] == "class"
    assert targets(g, thing) == {("Thing", "direct"), ("Thing.__init__", "candidate")}
    assert g.nodes[call(g, "self.go")[0]]["resolved"] == "method"
    assert targets(g, call(g, "self.go")[0]) == {("Thing.go", "candidate")}
    assert g.nodes[call(g, "helpers.run")[0]]["resolved"] == "imported"
    builtin = call(g, "len")[0]
    assert g.nodes[builtin]["resolved"] == "builtin" and out(g, builtin, M.CALL_LAYER) == []
    dynamic = call(g, "cb")[0]
    assert g.nodes[dynamic]["resolved"] == "dynamic"
    unresolved = out(g, dynamic, M.CALL_LAYER, certainty="unresolved")[0][0]
    assert g.nodes[unresolved]["reason"] == "引数に束縛された値の呼び出し"
    expr_call = one(g, kind=M.CALL, callee="<expr>")[0]
    assert g.nodes[expr_call]["resolved"] == "dynamic" and g.nodes[expr_call]["callee_name"] == ""
    unknown = call(g, "missing")[0]
    assert g.nodes[unknown]["resolved"] == "unknown"
    target = out(g, unknown, M.CALL_LAYER)[0][0]
    assert target == "m.py::?callee:missing" and g.nodes[target]["kind"] == M.UNRESOLVED
    decorated = call(g, "wrapped")[0]
    assert g.nodes[decorated]["resolved"] == "candidate"
    assert targets(g, decorated) == {("wrapped", "candidate"), ("deco.<locals>.wrapper", "candidate")}


def test_every_node_has_file_line_col():
    g = graph('''
        x = 1 + \\
            f(2)

        def g():
            return x
    ''')
    for node, data in g.nodes(data=True):
        assert data["file"] == "m.py" and data["line"] >= 1 and data["col"] >= 1, node
    # the backslash continuation keeps the original line numbers
    assert one(g, kind=M.CALL, callee="f")[1]["line"] == 2
    assert (one(g, kind=M.FUNC, name="g")[1]["line"]) == 4


def test_fstring_fields_are_expressions():
    g = graph('''
        def f(name, width):
            return f"{name!r:>{width}} {len(name)=}"
    ''')
    assert g.nodes[call(g, "len")[0]]["line"] == 2
    assert var(g, "f#1", "width")[1]["flags"] == "param+use"
    assert one(g, kind=M.OPE, type="FString")[1]["line"] == 2


# -- the positioned parse does not change the parser's output ---------------------------------------------
REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("relative", ["src/orionparser/languages/python/lexer.py",
                                      "src/orionparser/analysis/call_tree.py",
                                      "tests/conformance/py_runtime_cases/r18_match.py"])
def test_parse_with_positions_returns_the_same_tree(relative):
    from orionparser.languages.python.parser import parse_source
    from orionparser.languages.python.positions import parse_with_positions

    source = (REPO / relative).read_text(encoding="utf-8")
    positioned = parse_with_positions(source)
    plain = parse_source(source)
    assert json.dumps(positioned.tree, sort_keys=True, default=repr) == json.dumps(plain, sort_keys=True,
                                                                                    default=repr)
    assert positioned.positions and positioned.errors == []


# -- PEP 695, positional-only parameters, f-string calls ------------------------------------------
def test_pep695_type_parameter_scopes():
    g = graph('''
        class Box[T: int, *Ts](Base[T]):
            def get[S](self, x: S) -> T:
                return x

        type Pair[K = str] = tuple[K, K]
    ''')
    tp_id, tp = one(g, kind=M.BLOCK, scope_kind="type params", qualname="<generic parameters of Box>")
    assert out(g, one(g, kind=M.TYPE, name="Box")[0], M.AST, role="type_params")[0][0] == tp_id
    assert var(g, tp["scope_key"], "T")[1]["flags"] == "def_local+use+type_param"
    assert var(g, tp["scope_key"], ".type_params")[1]["binding"] == "cell"
    assert var(g, "Box#1", "__type_params__")[1]["flags"] == "def_local"
    bound = one(g, kind=M.BLOCK, scope_kind="type variable", type_param="T")[1]
    assert bound["qualname"] == "<generic parameters of Box>.T"
    method_tp = one(g, kind=M.BLOCK, scope_kind="type params", qualname="Box.<generic parameters of get>")[1]
    assert var(g, method_tp["scope_key"], "__classdict__")[1]["binding"] == "free"
    assert one(g, kind=M.FUNC, name="get")[1]["qualname"] == "Box.get"        # the type-parameter scope is transparent
    alias = one(g, kind=M.BLOCK, scope_kind="type alias")[1]
    assert alias["qualname"] == "Pair" and var(g, alias["scope_key"], "K")[1]["binding"] == "free"


def test_positional_only_parameters():
    g = graph('''
        def f(a, b=1, /, c=2, *, d):
            return a
    ''')
    kinds = {g.nodes[v]["name"]: g.nodes[v]["param_kind"] for v, _ in out(g, "m.py::f", M.AST, role="param")}
    assert kinds == {"a": "posonly", "b": "posonly", "c": "normal", "d": "kwonly"}


def test_fstring_fields_with_nested_quotes_and_specs():
    g = graph('''
        def f(rows, width):
            return f"{", ".join(name(r) for r in rows)!r:>{width}} {len(rows)=}"
    ''')
    assert {d["callee"] for _, d in nodes(g, kind=M.CALL)} == {"<expr>", "name", "len"}
    assert var(g, "f#1", "width")[1]["flags"] == "param+use"
    fstring = one(g, kind=M.OPE, type="FString")[0]
    assert len(out(g, fstring, M.AST, role="item")) == 3       # the value, the nested spec field, len(rows)
