"""Regressions for the ninth independent audit of the C analysis, Maker N's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.3): the dataflow through a GNU statement expression in an arm of `?:`,
on the right of `&&` / `||`, in loop conditions and nested ones (D9), what Clang's CFG builder folds inside a
statement expression, and the types of the names a statement expression declares, so that sizeof of it is a
constant in enumerators, static assertions, array bounds, case labels and bit-field widths (D1).  The expected
pairs and values are clang 18.1.8's (DumpCFG reaching definitions; -std=c17 -fgnu-keywords, per target with the
builtin sysroot), checked by hand; tests/conformance/c_cases/a9n_* and c_pedantic/a9n_* compare with clang
mechanically."""
import shutil
import sys
import textwrap
from pathlib import Path

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import graph_of

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))
import c_dfg_oracle as dfg_oracle  # noqa: E402

_TRIPLES = {"arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}

_DECLS = "int d1_x(void); int d2_x(void); int d3_x(void); int u1_x(int); int u2_x(int); int c(void);\n"


def _pairs(tmp_path, body):
    g = graph_of(tmp_path, _DECLS + textwrap.dedent(body))
    validate_graph(g)
    return dfg_oracle.orion_pairs(g)["t"]


# -- D9: a statement expression is evaluated where it stands in its expression ---------------------------------
@pytest.mark.parametrize("body, expected", [
    # in an arm of ?: (then / else / both), on the right of && / ||, in an initializer
    ("int t(int p) {\n int x = d1_x();\n p ? ({ x = d2_x(); 0; }) : 1;\n u1_x(x);\n return 0;\n}\n",
     {("d1_x", "u1_x"), ("d2_x", "u1_x")}),
    ("int t(int p) {\n int x = d1_x();\n p ? 1 : ({ x = d2_x(); 0; });\n u1_x(x);\n return 0;\n}\n",
     {("d1_x", "u1_x"), ("d2_x", "u1_x")}),
    ("int t(int p) {\n int x = d1_x();\n int y = p ? ({ x = d2_x(); 1; })\n : ({ x = d3_x(); 2; });\n"
     " u1_x(x);\n return y;\n}\n", {("d2_x", "u1_x"), ("d3_x", "u1_x")}),
    ("int t(int p) {\n int x = d1_x();\n p && ({ x = d2_x(); 1; });\n u1_x(x);\n return 0;\n}\n",
     {("d1_x", "u1_x"), ("d2_x", "u1_x")}),
    ("int t(int p) {\n int x = d1_x();\n p || ({ x = d2_x(); 1; });\n u1_x(x);\n return 0;\n}\n",
     {("d1_x", "u1_x"), ("d2_x", "u1_x")}),
    # nested statement expressions, a loop in one, a `return` in one
    ("int t(int p, int q) {\n int x = d1_x();\n p ? ({ q ? ({ x = d2_x(); 0; }) : 0;\n u1_x(x);\n 0; }) : 0;\n"
     " u2_x(x);\n return 0;\n}\n", {("d1_x", "u1_x"), ("d2_x", "u1_x"), ("d1_x", "u2_x"), ("d2_x", "u2_x")}),
    ("int t(int p) {\n int x = d1_x();\n p ? ({ for (int i = 0; i < p; i++)\n x = d2_x();\n u1_x(x);\n 0; }) : 0;\n"
     " u2_x(x);\n return 0;\n}\n", {("d1_x", "u1_x"), ("d2_x", "u1_x"), ("d1_x", "u2_x"), ("d2_x", "u2_x")}),
    ("int t(int p) {\n int x = d1_x();\n p ? ({ if (c())\n return 0;\n x = d2_x();\n 0; }) : 1;\n u1_x(x);\n"
     " return 0;\n}\n", {("d1_x", "u1_x"), ("d2_x", "u1_x")}),
    # in the conditions of if / while / for, in the update of a for
    ("int t(int p) {\n int x = d1_x();\n if (p && ({ x = d2_x(); 1; }))\n u1_x(x);\n u2_x(x);\n return 0;\n}\n",
     {("d2_x", "u1_x"), ("d1_x", "u2_x"), ("d2_x", "u2_x")}),
    ("int t(int p) {\n int x = d1_x();\n while (({ u1_x(x); p; }) && ({ x = d2_x(); c(); }))\n c();\n"
     " u2_x(x);\n return 0;\n}\n", {("d1_x", "u1_x"), ("d2_x", "u1_x"), ("d1_x", "u2_x"), ("d2_x", "u2_x")}),
])
def test_a_statement_expression_runs_on_the_paths_through_it(tmp_path, body, expected):
    assert _pairs(tmp_path, body) == expected


# -- what CFGBuilder's tryEvaluateBool folds inside a statement expression --------------------------------------
@pytest.mark.parametrize("operand, pruned", [
    ("({ c(); 1; })", True),                 # (the call: a side effect, skipped)
    ("({ int k = 1; 1; })", True),
    ("({ 1 ?: 0; })", True),
    ("({ c(); 1 ? 1 : 0; })", True),
    ("({ c(); 1 ?: 0; })", False),           # (the GNU ?: temporary is destroyed after a side effect)
    ("({ 0; (c(), (1 ?: 0)); })", False),
    ("(c(), ({ 1 ?: 0; }))", False),
    ("({ c(); 1 ? 1 : (1 ?: 0); })", True),  # (in the arm not taken: never made)
    ("({ 1 ?: 0; c(); 1; })", True),         # (destroyed at the end of its own statement)
    ("({ int k = 1; c(); 1; })", False),     # (an automatic object of the block, destroyed after the side effect)
    ("({ { int k = 1; } c(); 1; })", True),  # (destroyed with the inner block, before it)
    ("({ int f(void); c(); 1; })", True),    # (a function declaration is no object)
    ("({ extern int e; c(); 1; })", True),
])
def test_what_clang_folds_inside_a_statement_expression(tmp_path, operand, pruned):
    pairs = _pairs(tmp_path, f"int t(int p) {{\n int x = d1_x();\n (p || {operand}) ? c() : (x = d2_x());\n"
                             f" u1_x(x);\n return 0;\n}}\n")
    assert pairs == ({("d1_x", "u1_x")} if pruned else {("d1_x", "u1_x"), ("d2_x", "u1_x")})


@pytest.mark.parametrize("condition, pruned", [
    # the right operand of && / || whose left does not fold: the end of its scopes does not fail
    ("(p || ({ c(); 1 ?: 0; })) + 0", True),
    ("(c() || ({ c(); 1 ?: 0; })) ?: 0", True),
    ("(p || ({ int k = 1; c(); 1; })) + 0", True),
    ("(0 || ({ c(); 1 ?: 0; })) + 0", False),
    ("((p || 1) && ({ c(); 1 ?: 0; })) + 0", False),
    ("({ c(); 1 ?: 0; }) + 0", False),
    ("p || ({ c(); 1 ?: 0; })", False),      # (the `||` is the whole condition folded)
])
def test_the_right_of_a_logical_operator_whose_left_does_not_fold(tmp_path, condition, pruned):
    pairs = _pairs(tmp_path, f"int t(int p) {{\n int x = d1_x();\n ({condition}) ? c() : (x = d2_x());\n"
                             f" u1_x(x);\n return 0;\n}}\n")
    assert pairs == ({("d1_x", "u1_x")} if pruned else {("d1_x", "u1_x"), ("d2_x", "u1_x")})


@pytest.mark.parametrize("body, expected", [
    # a loop's back edge enters the first statement evaluated, not one of a statement expression never evaluated
    ("int t(int p) {\n int x = d1_x();\n while (({ 1 ? 0 : ({ u1_x(x); c(); }); c(); }))\n c();\n u2_x(x);\n"
     " return 0;\n}\n", {("d1_x", "u2_x")}),
    # a `return` inside a statement expression goes to Exit even when Exit was placed among its statements
    ("int die(void) __attribute__((noreturn));\nint t(int p) {\n int x = d1_x();\n"
     " while (({ 0 ? die() : 0; 0; }) + ({ if (c()) { x = d2_x(); return 0; } 0; }))\n u1_x(x);\n u2_x(x);\n"
     " return 0;\n}\n", {("d1_x", "u1_x"), ("d1_x", "u2_x")}),
])
def test_the_edges_around_statement_expressions_in_loops(tmp_path, body, expected):
    assert _pairs(tmp_path, body) == expected


def test_a_parenthesized_logical_condition_is_folded_whole(tmp_path):
    # (`if ((A || B))`: a ParenExpr, folded by ExprConstant as a whole - the `||` is the root of that fold)
    pairs = _pairs(tmp_path, "int t(int p) {\n int x = d1_x();\n if ((c() || ({ c(); 1 ?: 0; })))\n c();\n"
                             " else\n u1_x(x);\n return 0;\n}\n")
    assert pairs == {("d1_x", "u1_x")}


@pytest.mark.skipif(not shutil.which("clang"), reason="needs clang")
def test_generated_statement_expressions_agree_with_clangs_cfg(tmp_path):
    bad = []
    for index in range(60):
        text = dfg_oracle.generated(11, index)
        if "({" not in text:
            continue
        clang, orion = dfg_oracle.compare_text(text, tmp_path)
        if clang != orion:
            bad.append((index, sorted(clang - orion), sorted(orion - clang)))
    assert bad == []


# -- D1: the names a statement expression declares ---------------------------------------------------------------
def _enums(tmp_path, monkeypatch, target, text):
    if target != "x86_64":
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    path = tmp_path / "e.c"
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=True), root=tmp_path)
    return {d["name"]: d.get("value") for _, d in g.nodes(data=True) if d["kind"] == M.VAR
            and d.get("role") == "enumerator"}


_SIZES = """\
    void f(char p) {
      char c;
      enum {
        E1 = sizeof ({ int k = 0; k; }),
        E2 = sizeof ({ int (*q)[4] = 0; *q; }),
        E3 = sizeof *({ int (*q)[4] = 0; q; }),
        E4 = sizeof ({ typedef long T; T t = 0; t; }),
        E5 = sizeof ({ struct S { char c[7]; } s; s; }),
        E6 = sizeof ({ int k = 0; { double k = 0; } k; }),
        E7 = sizeof ({ long long c = 0; c; }),
        E8 = sizeof ({ int j = 0; c; }),
        E9 = sizeof ({ long p = 0; p; }),
        E10 = sizeof ({ int m = 0; ({ long n = 0; n; }); }),
        E11 = sizeof ({ double a[3]; a; }),
        E12 = sizeof ({ long double d = 0; d; }),
        E13 = sizeof ({ void *v = 0; v; }),
        E14
      };
    }
    """


@pytest.mark.parametrize("target, expected", [
    ("x86_64", dict(E1=4, E2=8, E3=16, E4=8, E5=7, E6=4, E7=8, E8=1, E9=8, E10=8, E11=8, E12=16, E13=8, E14=9)),
    ("arm", dict(E1=4, E2=4, E3=16, E4=4, E5=7, E6=4, E7=8, E8=1, E9=4, E10=4, E11=4, E12=8, E13=4, E14=5)),
    ("aarch64", dict(E1=4, E2=8, E3=16, E4=8, E5=7, E6=4, E7=8, E8=1, E9=8, E10=8, E11=8, E12=16, E13=8, E14=9)),
])
def test_sizeof_a_statement_expression_with_its_own_names(tmp_path, monkeypatch, target, expected):
    assert _enums(tmp_path, monkeypatch, target, _SIZES) == expected


def _first_error(tmp_path, text):
    path = tmp_path / "g.c"
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    try:
        build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=True), root=tmp_path)
    except Exception as error:      # noqa: BLE001 - the message is checked
        return str(error).splitlines()[0].split(".c:", 1)[-1]
    return None


@pytest.mark.parametrize("text, error", [
    ('void f(void) { enum { H = sizeof ({ int k = 0; k; }) }; _Static_assert(H == 5, "h"); }',
     "1:72: static assertion failed"),
    ('void f(void) { _Static_assert(sizeof *({ int (*q)[4] = 0; q; }) == 15, "x"); }',
     "1:31: static assertion failed"),
    ('void f(void) { int a[sizeof ({ short k = 0; k; }) == 4 ? 1 : -1]; (void)a; }',
     "1:22: 'a' declared as an array with a negative size"),
    ('void f(int v) { switch (v) { case sizeof ({ char k = 0; k; }): break; case 1: break; } }',
     "1:76: duplicate case value '1'"),
    ('void f(void) { struct B { int b : sizeof ({ double d = 0; d; }) * 5; }; }',
     "1:31: width of bit-field 'b' (40 bits) exceeds the width of its type (32 bits)"),
    ('void f(void) { struct B { int a; int : sizeof ({ double d = 0; d; }) * 5; }; }',
     "1:34: width of anonymous bit-field (40 bits) exceeds the width of its type (32 bits)"),
    ('void f(void) { enum { A = sizeof ({ short k = 0; k; }), B }; _Static_assert(B == 2, "b"); }',
     "1:77: static assertion failed"),
    ('void f(void) { int a[sizeof ({ char k = 0; k; }) * 3]; _Static_assert(sizeof a == 12, "a"); }', None),
])
def test_a_constant_with_a_statement_expression_is_checked(tmp_path, text, error):
    assert _first_error(tmp_path, text) == error
