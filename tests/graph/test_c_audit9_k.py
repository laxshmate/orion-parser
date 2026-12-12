"""Regressions for the ninth independent audit of the C analysis, Maker K's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.2): the sized __sync builtins (D7), the initializers clang drops inside
excess / replaced lists (D8), the dataflow over Clang's CFG inside expressions (D9)."""
import shutil
import sys
from pathlib import Path

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import validate_graph

from test_c_builder import find, graph_of

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "conformance"
sys.path.insert(0, str(TOOLS))
import c_dfg_oracle as dfg_oracle  # noqa: E402


# -- D7: __sync_* resolve to the builtin sized by the pointee (SemaBuiltinAtomicOverloaded) -----------------
def test_sync_builtins_resolve_to_the_sized_builtin(tmp_path):
    g = graph_of(tmp_path, """\
        short s; long long ll; char *pc; _Bool b; int i;
        void f(void) {
          __sync_fetch_and_add(&i, 1);
          __sync_fetch_and_or_4(&s, 1);
          __sync_val_compare_and_swap(&ll, 1, 2);
          __sync_lock_release(&b);
          __sync_swap(&pc, 0);
          __sync_fetch_and_max(&i, 1);
          __sync_synchronize();
        }
        """)
    validate_graph(g)
    calls = sorted((d["line"], d["callee_name"], d.get("callee_written")) for _, d in g.nodes(data=True)
                   if d["kind"] == M.CALL)
    assert calls == [(3, "__sync_fetch_and_add_4", "__sync_fetch_and_add"),
                     (4, "__sync_fetch_and_or_2", "__sync_fetch_and_or_4"),
                     (5, "__sync_val_compare_and_swap_8", "__sync_val_compare_and_swap"),
                     (6, "__sync_lock_release_1", "__sync_lock_release"),
                     (7, "__sync_swap_8", "__sync_swap"),
                     (8, "__sync_fetch_and_max", None),
                     (9, "__sync_synchronize", None)]
    # the callee's Use and the builtin Func are the sized one (Clang's DeclRefExpr)
    uses = sorted(d["name"] for _, d in g.nodes(data=True) if d["kind"] == M.USE and d.get("access") == "call")
    assert "__sync_fetch_and_add_4" in uses and "__sync_fetch_and_add" not in uses
    assert find(g, M.FUNC, name="__sync_fetch_and_add_4", builtin=True)
    assert not find(g, M.FUNC, name="__sync_fetch_and_add")


# -- D8: everything inside a dropped item is dropped; a later list for the subobject replaces a list --------
def _flags(g):
    lists = sorted((d["line"], d["col"], n) for n, d in g.nodes(data=True)
                   if d["kind"] == M.INIT and d.get("type") == "list")
    out = []
    for _, _, node in lists:
        items = sorted((e["index"], v) for _, v, e in g.out_edges(node, data=True)
                       if e["layer"] == M.AST and e["role"] == "item")
        out.append([bool(g.nodes[v].get("excess") or g.nodes[v].get("overridden")) for _, v in items])
    return out


def test_items_inside_an_excess_list_are_dropped(tmp_path):
    g = graph_of(tmp_path, """\
        struct P { int x, y; };
        struct Q { struct P p[2]; };
        struct Q q = { { { 1, 2 }, { 3, 4 }, { 5, { 6 } } } };
        """)
    assert _flags(g) == [[False], [False, False, True], [False, False], [False, False], [True, True], [True]]


def test_a_later_list_for_the_subobject_replaces_the_earlier_list(tmp_path):
    g = graph_of(tmp_path, """\
        struct P { int x, y; };
        struct Q { struct P p[2]; int n; };
        struct Q a = { .p[0] = { 1, 2 }, .p = { [1] = { 7 } } };
        struct Q b = { .p[0] = { 1 }, .p[0].x = 3 };
        """)
    # a: `.p[0] = {1, 2}` goes with its list; b: `.p[0].x = 3` updates the list of `.p[0]`, which stays
    assert _flags(g) == [[True, False], [True, True], [False], [False],
                         [False, False], [True]]


# -- D9: the dataflow inside an expression follows Clang's CFG ------------------------------------------------
def _pairs(tmp_path, text):
    g = graph_of(tmp_path, text)
    validate_graph(g)
    return dfg_oracle.orion_pairs(g)["t"]


def test_an_assignment_under_a_condition_defines_on_its_paths_only(tmp_path):
    pairs = _pairs(tmp_path, """\
        int d1_b(void); int d2_b(void); int u1_b(int); int d1_a(void); int d2_a(void); int u1_a(int);
        int u2_a(int); int c1(void);
        int t(int p) {
          int b = d1_b();
          int a = d1_a();
          p ? (b = d2_b()) : 0;
          u1_b(b);
          if (c1() && (a = d2_a()))
            u1_a(a);
          u2_a(a);
          return 0;
        }
        """)
    assert pairs == {("d1_b", "u1_b"), ("d2_b", "u1_b"), ("d2_a", "u1_a"), ("d1_a", "u2_a"), ("d2_a", "u2_a")}


def test_reads_after_a_definition_in_the_same_statement_see_it(tmp_path):
    pairs = _pairs(tmp_path, """\
        int d1_x(void); int d2_x(void); int d3_x(void); int u1_x(int); int u2_x(int); int u3_x(int); int c(void);
        int g2(int, int);
        int t(int p) {
          int x = d1_x();
          (x = d2_x(), u1_x(x));
          g2(x = d3_x(), u2_x(x));
          c() || (u3_x(x), 0);
          return 0;
        }
        """)
    assert pairs == {("d2_x", "u1_x"), ("d3_x", "u2_x"), ("d3_x", "u3_x")}


def test_a_condition_clang_folds_prunes_inside_the_expression(tmp_path):
    pairs = _pairs(tmp_path, """\
        int d1_x(void); int d2_x(void); int d3_x(void); int u1_x(int); int u2_x(int); int c(void);
        int t(int p) {
          int x = d1_x();
          (p || 1) || (x = d2_x());
          u1_x(x);
          do { x = d3_x(); } while ((p || 1));
          u2_x(x);
          return 0;
        }
        """)
    # `(p || 1)` folds to true (ExprConstant: X || 1): the right side is never evaluated, the loop never ends
    assert pairs == {("d1_x", "u1_x")}


@pytest.mark.skipif(not shutil.which("clang"), reason="needs clang")
@pytest.mark.parametrize("gnu", [True, False])
def test_generated_functions_agree_with_clangs_cfg(tmp_path, gnu):
    bad = []
    for index in range(120):
        text = dfg_oracle.generated(7, index, gnu=gnu)
        clang, orion = dfg_oracle.compare_text(text, tmp_path, gnu=gnu)
        if clang != orion:
            bad.append((index, sorted(clang - orion), sorted(orion - clang)))
    assert bad == []
