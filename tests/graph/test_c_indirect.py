"""Candidate callees of function-pointer calls (docs/specs/c-property-graph-spec.md §6.4).

Every expectation is derived from the C text (what a call can reach when statement order is ignored), not copied
from the builder's output.  The runtime check against real runs is tools/conformance/check_c_indirect_calls.py.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_indirect import resolve_indirect
from orionparser.graph.project import merge_graphs
from orionparser.graph.render import to_dot, to_mermaid, to_svg
from orionparser.graph.views import build_view

SRC = Path(__file__).resolve().parents[2] / "src"

PRELUDE = """\
typedef int (*fn_t)(int);
static int f(int x) { return x + 1; }
static int g(int x) { return x + 2; }
static int h(int x) { return x + 3; }
"""


def icalls(g):
    """{call text: (set of candidate function names, complete)} of the indirect calls of a graph."""
    found = {}
    for node, data in g.nodes(data=True):
        if data["kind"] == M.CALL and data["resolved"] == M.FUNCPTR:
            names = {g.nodes[v]["name"] for _, v, d in g.out_edges(node, data=True)
                     if d["layer"] == M.CALL_LAYER and d.get("resolution") == M.INDIRECT}
            found[data["text"]] = (names, data["indirect"]["complete"])
    return found


@pytest.fixture
def run(c_graph):
    def make(body, prelude=PRELUDE, name="main.c"):
        return icalls(c_graph(prelude + body, name=name))
    return make


# -- what flows where ---------------------------------------------------------------------------
def test_assignments_initializers_and_tables(run):
    got = run("""\
        struct ops { const char *name; fn_t cb; };
        static const struct ops tab[] = { {"f", f}, {"g", g} };
        static fn_t arr[3] = { [2] = h };
        int main(void)
        {
            fn_t p = f;
            struct ops o = { .cb = g };
            p = h;
            return p(1) + o.cb(2) + tab[0].cb(3) + arr[1](4);
        }
        """)
    assert got["p(1)"] == ({"f", "h"}, True)
    assert got["o.cb(2)"] == ({"f", "g"}, True)          # one container per struct type and member name
    assert got["tab[0].cb(3)"] == ({"f", "g"}, True)
    assert got["arr[1](4)"] == ({"h"}, True)


def test_parameters_returns_ternary_cast_and_pointer_to_pointer(run):
    got = run("""\
        static int call(fn_t cb, int v) { return cb(v); }
        static fn_t pick(int n) { return n ? f : g; }
        static void set(fn_t *out) { *out = h; }
        int main(int argc, char **argv)
        {
            fn_t q = 0, r;
            void *v = (void *)f;
            set(&q);
            r = (fn_t)v;
            return call(f, 1) + call(g, 2) + pick(1)(3) + q(4) + r(5) + (argc ? f : g)(6);
        }
        """)
    assert got["cb(v)"] == ({"f", "g"}, True)
    assert got["pick(1)(3)"] == ({"f", "g"}, True)
    assert got["q(4)"] == ({"h"}, True)
    assert got["r(5)"] == ({"f"}, True)
    assert got["(argc ? f : g)(6)"] == ({"f", "g"}, True)


def test_a_pointer_that_holds_two_things_does_not_mix_the_functions(run):
    got = run("""\
        struct A { fn_t cb; };
        struct B { fn_t cb; };
        int main(void)
        {
            struct A a = { f };
            struct B b = { g };
            fn_t p = h;
            fn_t *pp = &p;
            return a.cb(1) + b.cb(2) + (*pp)(3);
        }
        """)
    assert got["a.cb(1)"] == ({"f"}, True)
    assert got["b.cb(2)"] == ({"g"}, True)
    assert got["(*pp)(3)"] == ({"h"}, True)


def test_functions_are_not_taken_from_pointers_to_data(run):
    # the union holds a function pointer and a data pointer: a data pointer variable read from it never holds
    # a function (that is why one lua_CFunction does not reach every char * of a program)
    got = run("""\
        union u { void *p; fn_t f; };
        static char *text;
        int main(void)
        {
            union u v;
            v.f = f;
            text = (char *)v.p;
            return ((fn_t)v.p)(1);
        }
        """)
    assert got["((fn_t)v.p)(1)"] == ({"f"}, True)


# -- complete / not complete ----------------------------------------------------------------------
def test_integer_made_a_pointer_is_not_closed_and_keeps_a_fallback(c_graph):
    g = c_graph(PRELUDE + """\
        static int two(int a, int b) { return a + b; }
        static unsigned long raw;
        int main(void)
        {
            fn_t p;
            raw = (unsigned long)f;
            (void)two;
            p = (fn_t)raw;
            return p(1) + (g, h)(2);
        }
        """)
    (call,) = [n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d["text"] == "p(1)"]
    verdict = g.nodes[call]["indirect"]
    assert verdict["complete"] is False and verdict["reasons"] == [M.WHY_INT_CAST]
    assert verdict["candidates"] == 0
    names = {g.nodes[n]["name"] for n in verdict["fallback"]}
    # every function whose address is taken and whose type fits (one int parameter, int result): not `two`
    assert names == {"f", "g", "h"}


def test_exported_function_of_a_library_has_open_parameters(run):
    got = run("""\
        int apply(fn_t cb, int v) { return cb(v); }
        static int local(fn_t cb) { return cb(1); }
        int use(void) { return local(g); }
        """)
    assert got["cb(v)"] == (set(), False)      # no main: outside code can call apply with anything
    assert got["cb(1)"] == ({"g"}, True)       # a static function is called from here only


def test_main_makes_the_unit_a_whole_program(run):
    got = run("""\
        int apply(fn_t cb, int v) { return cb(v); }
        int main(void) { return apply(f, 1); }
        """)
    assert got["cb(v)"] == ({"f"}, True)


def test_callbacks_handed_to_the_library_are_called_from_outside(run, c_graph):
    g = c_graph("""\
        typedef void (*vfn_t)(int);
        void signal(int, vfn_t);
        static fn2_t_unused;
        """.replace("static fn2_t_unused;\n", "") + """\
        static void on_sig(int s) { }
        static void run(vfn_t cb) { cb(1); }
        int main(void) { signal(2, on_sig); run(on_sig); return 0; }
        """)
    summary = g.graph["indirect"]
    escaped = {g.nodes[n]["name"] for n in summary["escaped"]}
    assert "on_sig" in escaped and summary["whole_program"] is True
    (call,) = [n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d["text"] == "cb(1)"]
    assert g.nodes[call]["indirect"]["complete"] is True      # the parameter of `run` is ours, not the library's


def test_a_struct_given_to_an_unanalyzed_function_is_not_closed(run):
    got = run("""\
        struct ops { fn_t cb; };
        void fill(struct ops *);
        int main(void)
        {
            struct ops s;
            s.cb = f;
            fill(&s);
            return s.cb(1);
        }
        """)
    assert got["s.cb(1)"] == ({"f"}, False)


def test_memcpy_between_the_same_struct_type_keeps_the_set_closed(run):
    got = run("""\
        void *memcpy(void *, const void *, unsigned long);
        struct ops { fn_t cb; };
        int main(void)
        {
            struct ops a = { f }, b;
            memcpy(&b, &a, sizeof a);
            return b.cb(1);
        }
        """)
    assert got["b.cb(1)"] == ({"f"}, True)


# -- the graph ----------------------------------------------------------------------------------------
def test_edges_and_node_attributes(c_graph):
    g = c_graph(PRELUDE + "int main(void) { fn_t p = f; return p(1) + f(2); }\n")
    (call,) = [n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d["text"] == "p(1)"]
    edges = [(g.nodes[v]["name"], d) for _, v, d in g.out_edges(call, data=True) if d["layer"] == M.CALL_LAYER]
    assert len(edges) == 1
    name, edge = edges[0]
    assert name == "f" and edge["certainty"] == M.CANDIDATE and edge["resolution"] == M.INDIRECT
    assert edge["complete"] is True and edge["via"] == "p" and edge["evidence"].endswith(":5")
    assert g.nodes[call]["indirect"] == {"complete": True, "reasons": [], "candidates": 1, "fallback": []}
    # a direct call carries none of it
    (direct,) = [n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d["text"] == "f(2)"]
    assert "indirect" not in g.nodes[direct]
    assert [d for _, _, d in g.out_edges(direct, data=True) if d["layer"] == M.CALL_LAYER] == [
        {"layer": "call", "certainty": "direct"}]
    assert g.graph["schema"] == M.GRAPH_SCHEMA_VERSION and M.FP_IR_KEY in g.graph


def test_no_assignment_still_gives_the_unresolved_callee(c_graph):
    g = c_graph("static void (*hook)(int);\nvoid run(int v) { if (hook) hook(v); }\n")
    (call,) = [n for n, d in g.nodes(data=True) if d["kind"] == M.CALL]
    (edge,) = [(g.nodes[v], d) for _, v, d in g.out_edges(call, data=True) if d["layer"] == M.CALL_LAYER]
    assert edge[0]["kind"] == M.UNRESOLVED and edge[1]["certainty"] == M.UNRESOLVED_CALL
    assert g.nodes[call]["reason"] == M.REASON_NO_ASSIGNMENT
    assert g.nodes[call]["indirect"]["complete"] is True      # a static pointer nobody assigns: closed and empty


def test_resolving_again_gives_the_same_graph(c_graph):
    g = c_graph(PRELUDE + "static fn_t t[] = { f, g };\nint main(void) { return t[0](1) + t[1](2); }\n")
    before = sorted((u, v, tuple(sorted(d.items()))) for u, v, d in g.edges(data=True))
    resolve_indirect(g)
    resolve_indirect(g)
    assert sorted((u, v, tuple(sorted(d.items()))) for u, v, d in g.edges(data=True)) == before


def test_units_are_solved_together_after_the_merge(c_graph):
    a = c_graph(PRELUDE + """\
        int apply(fn_t cb, int v) { return cb(v); }
        extern fn_t hook;
        int fire(int v) { return hook(v); }
        """, name="a.c")
    b = c_graph("""\
        typedef int (*fn_t)(int);
        int apply(fn_t cb, int v);
        int fire(int v);
        fn_t hook;
        static int k(int x) { return x; }
        static int m(int x) { return -x; }
        int main(void) { hook = m; return apply(k, 1) + fire(2); }
        """, name="b.c")
    assert icalls(a)["cb(v)"] == (set(), False)           # alone, apply is a library function
    merged = merge_graphs([a, b])
    got = icalls(merged)
    assert got["cb(v)"] == ({"k"}, True)
    assert got["hook(v)"] == ({"m"}, True)


def test_static_functions_of_the_same_name_stay_apart_in_a_merge(c_graph):
    one = c_graph("""\
        typedef int (*fn_t)(int);
        static int h(int x) { return 1; }
        int run_a(int v) { fn_t p = h; return p(v); }
        """, name="a.c")
    two = c_graph("""\
        typedef int (*fn_t)(int);
        static int h(int x) { return 2; }
        int run_b(int v) { fn_t p = h; return p(v); }
        """, name="b.c")
    merged = merge_graphs([one, two])
    targets = {}
    for node, data in merged.nodes(data=True):
        if data["kind"] == M.CALL and data["resolved"] == M.FUNCPTR:
            (target,) = [v for _, v, d in merged.out_edges(node, data=True) if d.get("resolution") == M.INDIRECT]
            targets[data["file"]] = merged.nodes[target]["file"]
    assert targets == {"a.c": "a.c", "b.c": "b.c"}


# -- views ---------------------------------------------------------------------------------------------
SOURCE_OPEN = PRELUDE + """\
static unsigned long raw;
int main(void)
{
    fn_t known = f, p;
    raw = (unsigned long)g;
    p = (fn_t)raw;
    return known(1) + p(2);
}
"""


def test_calltree_marks_indirect_edges_and_open_sets(c_graph):
    g = c_graph(SOURCE_OPEN)
    view = build_view(g, "calltree", "main")
    edges = {e["to"].split("::")[-1]: e for e in view["edges"]}
    assert edges["f"]["type"] == "call-indirect" and edges["f"]["resolution"] == "indirect"
    assert edges["f"]["complete"] is True and "note" not in edges["f"]
    unresolved = [e for e in view["edges"] if e["certainty"] == "unresolved"]
    assert len(unresolved) == 1                                     # p(2): no candidate at all
    assert any("候補は閉じていない" in w["message"] and "整数からポインタ" in w["message"] for w in view["warnings"])


def test_calltree_dashes_and_notes_in_every_format(c_graph):
    g = c_graph(PRELUDE + """\
        static unsigned long raw;
        static fn_t slot;
        int main(void)
        {
            slot = f;
            slot = (fn_t)raw;
            return slot(1);
        }
        """)
    view = build_view(g, "calltree", "main")
    (edge,) = [e for e in view["edges"] if e["type"] == "call-indirect"]
    assert edge["complete"] is False and "候補が閉じていない" in edge["note"]
    mermaid, dot, svg = to_mermaid(view), to_dot(view), to_svg(view)
    assert "-.->" in mermaid and "(候補は不完全)" in mermaid
    assert "style=dashed" in dot and "候補は不完全" in dot
    assert 'stroke-dasharray="6 4"' in svg and 'data-complete="false"' in svg and "候補は不完全" in svg


def test_complete_edges_carry_no_incomplete_note(c_graph):
    view = build_view(c_graph(PRELUDE + "int main(void) { fn_t p = f; return p(1); }\n"), "calltree", "main")
    (edge,) = [e for e in view["edges"] if e["type"] == "call-indirect"]
    assert edge["complete"] is True
    assert "候補は不完全" not in to_mermaid(view)


# -- analyze --------------------------------------------------------------------------------------------
def test_analyze_adds_indirect_pairs_after_the_existing_ones(tmp_path):
    source = PRELUDE + "int main(void) { fn_t p = g; return p(1) + f(2); }\n"
    (tmp_path / "prog.c").write_text(source, encoding="utf-8")
    (tmp_path / "prog.i").write_text('# 1 "prog.c"\n' + source, encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "orionparser", "analyze", str(tmp_path / "prog.i"), "--no-cache"],
                            capture_output=True,
                            env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(SRC)})
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    out = json.loads(result.stdout.decode("utf-8"))
    tree = out["call_tree"] if "call_tree" in out else out[0]["call_tree"]
    assert ["main", "f"] in tree["calls"] and ["main", "g", "indirect"] in tree["calls"]
    details = [d for d in tree["call_details"] if d["callee"] == "g"]
    assert details == [{"caller": "main", "callee": "g", "certainty": "candidate", "line": 5,
                        "resolution": "indirect", "complete": True}]
