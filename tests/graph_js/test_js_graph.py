"""JavaScript graph, stage J3: the nodes of statements, expressions, calls, imports and exports, the lists and
``analyze`` (docs/specs/javascript-property-graph-spec.md §5, §10, §14).

What is expected of the cases of tests/conformance/js_graph_cases is the references' answer: graph_answers.json is
written by ``check_js_graph.py CASES --answers tests/graph_js/graph_answers.json`` from acorn's tree (js_graph_oracle.cjs;
nothing of Orion is in it).  The tests marked ``node`` ask the references again.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.graph import js_model as J
from orionparser.graph import model as M
from orionparser.graph.js_analyze import analyze_js_graph
from orionparser.graph.js_builder import build_js_file, build_js_graph
from orionparser.graph.js_lists import build_js_rows
from test_js_names import TOOLS, graph, node, one

from check_js_graph import compare  # noqa: E402  (test_js_names puts the tools on the path)
from check_js_lists import compare as compare_lists  # noqa: E402
from js_scope_cases import read_cases  # noqa: E402

CASES = {case["name"]: case for case in read_cases(
    Path(__file__).resolve().parents[1] / "conformance" / "js_graph_cases")}
ANSWERS = json.loads((Path(__file__).parent / "graph_answers.json").read_text(encoding="utf-8"))


def test_every_case_has_an_answer():
    assert set(ANSWERS) == set(CASES) and all(answer["ok"] for answer in ANSWERS.values())


@pytest.mark.parametrize("name", sorted(CASES))
def test_nodes(name):
    assert compare(CASES[name], ANSWERS[name])["problems"] == []


@pytest.mark.parametrize("name", sorted(CASES))
def test_lists_and_analyze(name, tmp_path):
    assert compare_lists(CASES[name], ANSWERS[name], tmp_path, formats=name.startswith("modules"))["problems"] == []


@node
def test_references_confirm_the_answers(tmp_path):
    cases, answers = tmp_path / "cases.json", tmp_path / "answers.json"
    cases.write_text(json.dumps(list(CASES.values())), encoding="utf-8")
    done = subprocess.run([sys.executable, str(TOOLS / "check_js_graph.py"), str(cases), "--answers", str(answers)],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr[-1000:]
    assert json.loads(answers.read_text(encoding="utf-8")) == ANSWERS


@node
@pytest.mark.parametrize("mutation", ["new_dropped", "conditional_chain_rest", "import_name_dropped", "list_origin"])
def test_the_checks_notice_a_broken_builder(mutation):
    done = subprocess.run([sys.executable, str(TOOLS / "check_js_mutations.py"), "--mutation", mutation],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]


# -- how a file is read (Node decides: check_js_module_kind.py) ----------------------------------------------------
@pytest.mark.parametrize("name, package, text, goal, reason", [
    ("a.cjs", None, "return 1", J.COMMONJS, "extension"),
    ("a.js", None, "if (x) return; new.target", J.COMMONJS, "default"),
    ("a.js", '{"type": "commonjs"}', "return 1", J.COMMONJS, "package-type"),
    ("a.mjs", None, "await 1", J.MODULE, "extension"),
    ("a.js", '{"type": "module"}', "var x = 1", J.MODULE, "package-type"),
    ("a.js", None, "import 'x'", J.MODULE, "syntax-detection")])
def test_goals(tmp_path, name, package, text, goal, reason):
    if package:
        (tmp_path / "package.json").write_text(package, encoding="utf-8")
    (tmp_path / name).write_text(text, encoding="utf-8")
    g = build_js_file(tmp_path / name, name=name)
    file = g.nodes[f"{name}::@file"]
    assert (file["goal"], file["goal_reason"]) == (goal, reason)
    assert ("exports" in {d["name"] for _, d in g.nodes(data=True) if d["kind"] == M.VAR}) == (goal == J.COMMONJS)


def test_a_syntax_error_has_a_position(tmp_path):
    (tmp_path / "a.mjs").write_text("let a\nreturn 1", encoding="utf-8")
    with pytest.raises(ValueError, match="line 2, column 1"):
        build_js_file(tmp_path / "a.mjs")
    assert build_js_file(tmp_path / "a.mjs", source_type="commonjs").graph["goal"] == J.COMMONJS


# -- the shape of the graph (not a question for the references) ----------------------------------------------------
def test_bindings_start_at_what_declares_them():
    g = graph("import a from 'a'; let b, { c } = a; export default 1; function f(d) { try {} catch (e) {} }", J.MODULE)
    source = {g.nodes[v]["name"]: g.nodes[u] for u, v, d in g.edges(data=True)
              if d["layer"] == M.REF and d["access"] == J.A_BIND}
    assert {name: (d["kind"], d.get("type") or d.get("scope_kind")) for name, d in source.items()} == {
        "a": (J.IMPORT, None), "b": (M.OPE, "Declare"), "c": (M.OPE, "Assign"), "*default*": (J.EXPORT, None),
        "f": (M.FUNC, None), "d": (M.FUNC, None), "e": (M.BLOCK, "catch")}


def test_the_wrapper_is_no_target_of_block_functions():
    """ES §B.3.2.1: a parameter of the name prevents the var; Node's wrapper has parameters (asked V8:
    ``vm.compileFunction("{ function require(){return 1} } return require()", ["require"])(() => 2)`` is 2)."""
    g = graph("{ function require() {} } require('a')", J.COMMONJS)
    assert not [d for _, _, d in g.edges(data=True) if d.get("access") == J.A_ANNEXB]
    assert one(g, kind=J.IMPORT, form="require", module="a")


def test_entry_and_exits_of_names_that_look_like_them():
    g = graph("({ 'a#entry'() {}, a() {} })")
    assert sum(1 for _, d in g.nodes(data=True) if d["kind"] == M.ENTRY) == 3


def test_long_chains_are_no_recursion():
    source = "a" + ".b(c)" * 2000 + ";" + "x = [" * 300 + "]" * 300
    g = build_js_graph(source, path="a.js")
    assert sum(1 for _, d in g.nodes(data=True) if d["kind"] == M.CALL) == 2000


def test_refs_of_the_lists():
    g = graph("function f() { return f() } const g = () => 1, h = g; g(); class C {} new C; export { f, C }; "
              "var o = { m() {} }; export default function k() {} k()", J.MODULE)
    refs = {(row["kind"], row["name"]): row["refs"] for kind in ("functions", "classes", "globals")
            for row in build_js_rows([g], kind)}
    assert refs == {("function", "f"): 1, ("function", "g"): 2, ("class", "C"): 1, ("method", "m"): None,
                    ("function", "k"): 1, ("global", "g"): 2, ("global", "h"): 0, ("global", "o"): 0}


def test_analyze_says_what_is_missing():
    g = graph("let x = 1; x += 2; { let x = x } function f(a) { return a + x }")
    found = analyze_js_graph(g, "a.js")
    variables = found["data_flow"]["variables"]
    assert (variables["<module>.x"]["definitions"], variables["<module>.x"]["usages"]) == ([1, 1], [1, 1])
    assert variables["f.a"] == {"name": "a", "scope": "f", "decl_kind": "param", "definitions": [1], "usages": [1]}
    assert "<module>.x#2" in variables
    assert set(found["unavailable"]) == {"call_targets", "flows"} and found["data_flow"]["flows"] == []
    assert set(analyze_js_graph(g, "a.js", want_ct=False, want_df=False)) == {"file", "goal", "goal_reason", "symbols"}
