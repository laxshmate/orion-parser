"""JavaScript graph, stage J2: scopes and names (docs/specs/javascript-property-graph-spec.md §5, §6).

The expected bindings are the references': tests/graph_js/answers.json is written by
``check_js_names.py CASES --state … --answers tests/graph_js/answers.json`` for the cases on which V8's bytecode or
eslint-scope confirmed every name.  The tests marked ``node`` ask the references again.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from orionparser.graph import js_model as J
from orionparser.graph import model as M
from orionparser.graph.js_builder import build_js_graph
from orionparser.graph.js_model import validate_js_graph

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))

from check_js_names import Names, positions_wrong  # noqa: E402
from js_scope_cases import read_cases  # noqa: E402

CASES = {case["name"]: case for case in read_cases()}
ANSWERS = json.loads((Path(__file__).parent / "answers.json").read_text(encoding="utf-8"))


def references():
    node = shutil.which("node")
    if node is None or not (TOOLS / "node_modules" / "eslint-scope").exists():
        return False
    return subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip() == "v24.20.0"


node = pytest.mark.skipif(not references(), reason="needs Node 24.20.0 and `npm ci` in tools/conformance")


def graph(source, goal=J.SCRIPT):
    g = build_js_graph(source, path="a.js", goal=goal)
    assert validate_js_graph(g) == []
    assert positions_wrong(g, source) == []
    return g


def one(g, **attrs):
    found = [n for n, d in g.nodes(data=True) if all(d.get(k) == v for k, v in attrs.items())]
    assert len(found) == 1, (attrs, found)
    return found[0]


def test_every_case_has_a_confirmed_answer():
    assert set(ANSWERS) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_bindings(name):
    case = CASES[name]
    g = graph(case["source"], case["goal"])
    names = Names(g)
    found = {}
    for start, use in names.uses.items():
        data = g.nodes[use]
        found[f"{data['name']}@{start}"] = [*names.key(names.target[use]), names.edge[use]["certainty"],
                                            *(["maybe_tdz"] if data.get("maybe_tdz") else [])]
    assert found == ANSWERS[name]


@node
def test_scopes_of_the_running_program():
    done = subprocess.run([sys.executable, str(TOOLS / "check_js_scopes.py")], capture_output=True, text=True,
                          encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]


@node
def test_references_confirm_the_answers(tmp_path):
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(list(CASES.values())), encoding="utf-8")
    answers = tmp_path / "answers.json"
    done = subprocess.run([sys.executable, str(TOOLS / "check_js_names.py"), str(cases), "--state",
                           str(tmp_path / "state.jsonl"), "--jobs", "1", "--answers", str(answers)],
                          capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]
    assert json.loads(answers.read_text(encoding="utf-8")) == ANSWERS


@node
@pytest.mark.parametrize("mutation", ["next_binding", "no_annexb", "tdz_never"])
def test_the_checks_notice_a_broken_builder(mutation):
    done = subprocess.run([sys.executable, str(TOOLS / "check_js_mutations.py"), "--mutation", mutation],
                          capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]


# -- the shape of the graph (not a question for the references) -------------------------------------------------
def test_the_function_scoped_copy_of_a_block_function():
    g = graph("(function () { { function g() {} } g() })()")
    block = one(g, kind=M.VAR, name="g", decl_kind=J.D_FUNCTION)
    copy = one(g, kind=M.VAR, name="g", annexb=True)
    edges = [d for _, v, d in g.out_edges(block, data=True) if v == copy]
    assert [d["access"] for d in edges] == [J.A_ANNEXB]


def test_catch_var_binds_one_variable_and_writes_the_other():
    g = graph("try {} catch (e) { var e = 1 }")
    var, param = one(g, kind=M.VAR, decl_kind=J.D_VAR), one(g, kind=M.VAR, decl_kind=J.D_CATCH)
    accesses = {(d["access"], d.get("init")) for _, _, d in g.in_edges(var, data=True) if d["layer"] == M.REF}
    assert accesses == {(J.A_BIND, False)}
    assert {d["access"] for _, _, d in g.in_edges(param, data=True) if d["layer"] == M.REF} == {J.A_BIND, J.A_WRITE}


def test_with_gives_a_candidate_and_an_unresolved_target():
    g = graph("var x; with (o) { x }")
    use = one(g, kind=M.USE, name="x")
    edges = {g.nodes[v]["kind"]: d for _, v, d in g.out_edges(use, data=True) if d["layer"] == M.REF}
    assert edges[M.VAR]["certainty"] == M.CANDIDATE and edges[M.VAR]["basis"] == J.BASIS_DYNAMIC
    assert edges[M.UNRESOLVED]["certainty"] == M.UNRESOLVED_CALL


def test_names_without_a_declaration():
    g = graph("q = 1; q; Array; window; nowhere")
    assert g.nodes[one(g, kind=M.VAR, name="q")]["decl_kind"] == J.D_IMPLICIT
    assert g.nodes[one(g, kind=M.VAR, name="Array")]["builtin"] == "es"
    assert g.nodes[one(g, kind=M.VAR, name="window")]["builtin"] == "dom"
    assert g.nodes[one(g, kind=M.UNRESOLVED, name="nowhere")]["reason"] == M.REASON_UNDECLARED
    strict = graph("'use strict'; q = 1")
    assert one(strict, kind=M.UNRESOLVED, name="q")


def test_eval_marks():
    g = graph("function f() { let a; 'use strict'; eval(s); return a }")
    assert g.nodes["a.js::f"]["has_direct_eval"] and g.nodes["a.js::f"]["dynamic_scope"] == ["eval"]
    assert g.nodes[one(g, kind=M.VAR, name="a")]["written_by_eval"]
    assert g.nodes["a.js::@file"].get("dynamic_scope") is None
    for source in ("(0, eval)(s)", "const e = eval; e(s)", "f(eval)", "eval?.(s)", "new Function(s)", "globalThis.eval(s)"):
        assert graph(source).nodes["a.js::@file"]["dynamic_scope"] == ["indirect-eval"], source
    for source in ("typeof eval", "(function (eval) { (0, eval)(s) })", "class Function {} new Function(s)", "o.eval(s)"):
        assert "dynamic_scope" not in graph(source).nodes["a.js::@file"], source


def test_an_eval_can_write_to_arguments():
    g = graph("function f() { eval(s); return arguments } function h() { 'use strict'; eval(s); return arguments }")
    marks = {g.nodes[d["scope"]]["name"]: d.get("written_by_eval") for _, d in g.nodes(data=True)
             if d["kind"] == M.VAR and d["decl_kind"] == J.D_ARGUMENTS}
    assert marks == {"f": True, "h": None}


def test_names_of_the_prototype_of_the_global_object_are_known():
    g = graph("hasOwnProperty; constructor")
    assert {d["builtin"] for _, d in g.nodes(data=True) if d["kind"] == M.VAR} == {"es"}


def test_the_ids_of_many_functions_of_one_name():
    """The allocator that counts on gives the IDs of the shared one, which searches from #2 every time."""
    from orionparser.graph.js_builder import _Ids
    names = ["a", "a", "a#2", "a", "a#4", "a#4", "a", "a#2", "b", "a"] * 3
    fast, plain = _Ids(), M.IdAllocator()
    assert [fast.scoped("p", n) for n in names] == [plain.scoped("p", n) for n in names]


def test_columns_are_characters_and_ranges_utf16():
    g = graph('var a = "😀", b; b')
    data = g.nodes[one(g, kind=M.VAR, name="b")]
    assert (data["range"], data["line"], data["col"]) == ([14, 15], 1, 14)


def test_the_ids_are_stable_and_relative():
    source = "function f(a) { { let a } return a }"
    first, second = (build_js_graph(source, path="src/a.js") for _ in range(2))
    assert list(first.nodes) == list(second.nodes)
    assert "src/a.js::f:a" in first and "src/a.js::f" in first and "src/a.js::@file" in first


def test_qualnames():
    g = graph("class C { m() {} static s() {} #p() {} get x() { return 1 } set x(v) {} ['a' + b]() {} } "
              "const o = { k() {}, j: () => 1 }; const h = () => 1; xs.map(x => x); function f() { function g() {} }")
    found = [d["qualname"] for _, d in g.nodes(data=True) if d["kind"] == M.FUNC]
    assert found == ["C.m", "C.static s", "C.#p", "C.get x", "C.set x", "C.[computed]", "o.k", "o.j", "h", "<arrow>",
                     "f", "f.<locals>.g"]


def test_a_long_operator_chain_is_no_recursion():
    source = "x = " + " + ".join(["a"] * 3000)
    g = build_js_graph(source, path="a.js")
    assert sum(1 for _, d in g.nodes(data=True) if d["kind"] == M.USE) == 3001


def test_an_unknown_goal_and_a_syntax_error():
    with pytest.raises(ValueError):
        build_js_graph("1", goal="cjs")
    with pytest.raises(ValueError):
        build_js_graph("let let = 1")
