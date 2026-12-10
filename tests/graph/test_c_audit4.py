"""Regressions for the fourth independent audit of the C analysis (2026-12-10, docs/specs/c-property-graph-spec.md
§12.17): clang's CFG (noreturn calls, constant conditions, statement expressions in loop conditions), the dfg of
static locals and VLA bounds, graph shapes (typedef'd function declarations, typeof bounds, block-scope forward
declarations, prototype parameters), and the constraints Orion now rejects where Clang does."""
import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import child, find, graph_of, one, out, ref, var


def cfg_out(g, node):
    return sorted((g.nodes[v]["kind"], g.nodes[v].get("line"), d["branch"]) for v, d in out(g, node, M.CFG))


def stmt_at(g, kind, line):
    found = [n for n, d in g.nodes(data=True) if d["kind"] == kind and d.get("line") == line]
    assert len(found) == 1, (kind, line, found)
    return found[0]


def call_stmt(g, name):
    """The cfg node of the expression statement that is the call of ``name``."""
    return one(g, M.CALL, callee_name=name)


# -- clang's CFG ---------------------------------------------------------------------------------
def test_noreturn_calls_end_the_flow(tmp_path):
    g = graph_of(tmp_path, """\
        _Noreturn void die(void);
        void bye(int) __attribute__((noreturn));
        void exit(int);
        void s(void);
        int c(void);
        void f(int x)
        {
            if (c()) die();
            if (c()) bye(x);
            if (c()) exit(1);
            c() && (die(), 0);
            s();
        }
        """)
    validate_graph(g)
    exit_node = one(g, M.EXIT)
    for name in ("die", "bye", "exit"):
        node = [n for n in find(g, M.CALL, callee_name=name) if g.nodes[n]["line"] in (8, 9, 10)][0]
        assert [(v, d["branch"]) for v, d in out(g, node, M.CFG)] == [(exit_node, M.NORETURN)], name
    # a conditional noreturn call: the statement also goes on
    binary = one(g, M.OPE, type="Binary", name="&&")
    branches = sorted(d["branch"] for _, d in out(g, binary, M.CFG))
    assert branches == [M.FLOW, M.NORETURN]


def test_constant_conditions_prune_the_branch_never_taken(tmp_path):
    g = graph_of(tmp_path, """\
        void a(void); void b(void); int c(void);
        void f(void)
        {
            if (0) a(); else b();
            while (1) { if (c()) break; }
            do a(); while (0);
            switch (2) { case 1: a(); break; case 2: b(); break; default: a(); }
            for (; 0 ;) a();
        }
        """)
    validate_graph(g)
    sel = stmt_at(g, M.SEL, 4)
    assert [d["branch"] for _, d in out(g, sel, M.CFG)] == [M.FALSE]
    loop = stmt_at(g, M.LOOP, 5)
    assert sorted(d["branch"] for _, d in out(g, loop, M.CFG)) == [M.TRUE]
    do = stmt_at(g, M.LOOP, 6)
    assert [d["branch"] for _, d in out(g, do, M.CFG)] == [M.FALSE]
    switch = [n for n in find(g, M.SEL, type="switch")][0]
    cases = sorted(g.nodes[v].get("value") for v, d in out(g, switch, M.CFG))
    assert cases == [2]                                  # only `case 2`, no default edge
    for_loop = stmt_at(g, M.LOOP, 8)
    assert [d["branch"] for _, d in out(g, for_loop, M.CFG)] == [M.FALSE]


def test_statement_expression_in_a_loop_condition_is_evaluated_again(tmp_path):
    g = graph_of(tmp_path, """\
        void s5(void); void s6(void); int c3(void); int c2(void);
        void f(void)
        {
            while (({ s5(); c3(); }))
                s6();
            do { if (c2()) continue; s6(); } while (({ s5(); c3(); }));
        }
        """)
    s5_first = [n for n in find(g, M.CALL, callee_name="s5") if g.nodes[n]["line"] == 4][0]
    s6 = [n for n in find(g, M.CALL, callee_name="s6") if g.nodes[n]["line"] == 5][0]
    assert (s5_first, M.LOOP_BACK) in [(v, d["branch"]) for v, d in out(g, s6, M.CFG)]
    s5_second = [n for n in find(g, M.CALL, callee_name="s5") if g.nodes[n]["line"] == 6][0]
    jump = one(g, M.JUMP, type="continue")
    assert [(v, d["branch"]) for v, d in out(g, jump, M.CFG)] == [(s5_second, M.CONTINUE)]


def test_complexity_counts_branch_points_not_pruned_edges(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int a, int b)
        {
            if (0) return 1;
            asm goto("" : : : : out);
            return a ?: b;
        out:
            return 0;
        }
        """)
    assert g.nodes[one(g, M.FUNC, name="f")]["complexity"] == 3      # if, GNU ?:; asm goto is no branch point


# -- dfg -----------------------------------------------------------------------------------------
def test_static_local_initializer_reaches_no_use(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int a)
        {
            static int st = 5;
            int x = 1;
            st += a;
            return x + st;
        }
        """)
    st = var(g, "st")
    assert not out(g, st, M.DFG)
    x = var(g, "x")
    assert out(g, x, M.DFG)


def test_vla_bounds_are_read_where_clang_evaluates_them(tmp_path):
    g = graph_of(tmp_path, """\
        unsigned long f(int n)
        {
            unsigned long a = sizeof(int[n]);
            unsigned long b = _Alignof(int[n]);
            int (*p)[n] = 0;
            return a + b + (p != 0);
        }
        """)
    n = var(g, "n", role="param")
    lines = sorted(g.nodes[v]["line"] for v, _ in out(g, n, M.DFG))
    assert lines == [3]                         # sizeof evaluates the bound; _Alignof and `int (*p)[n]` do not


# -- graph shapes --------------------------------------------------------------------------------
def test_function_declared_through_a_function_typedef(tmp_path):
    g = graph_of(tmp_path, """\
        typedef int fn_t(int);
        fn_t decl1;
        int decl1(int x) { return x; }
        """)
    one(g, M.FUNC, name="decl1")
    assert not find(g, M.VAR, name="decl1")


def test_typeof_type_name_bounds_and_lengths(tmp_path):
    g = graph_of(tmp_path, """\
        int f(void)
        {
            __typeof__(int[3]) arr = { 1, 2, 3 };
            return arr[0];
        }
        """)
    arr = var(g, "arr")
    sizes = [v for v, d in out(g, arr, M.AST) if d["role"] == "size"]
    assert [g.nodes[s]["kind"] for s in sizes] == [M.NUM]
    assert g.nodes[arr]["array_lengths"] == []           # (as written: the declarator has no array)


def test_block_scope_forward_declaration_keeps_its_place(tmp_path):
    g = graph_of(tmp_path, """\
        int f(void)
        {
            struct q;
            struct q { int a; } v = { 1 };
            return v.a;
        }
        """)
    t = one(g, M.TYPE, name="q")
    places = [d.get("decl_place") for _, _, d in g.in_edges(t, data=True) if d["layer"] == M.AST]
    assert {"line": 3, "col": 5} in [{k: p[k] for k in ("line", "col")} for p in places if p]
    assert g.nodes[t]["line"] == 4


def test_prototype_vla_bound_refers_to_its_parameter(tmp_path):
    g = graph_of(tmp_path, """\
        void va(int n, int a[n]);
        """)
    params = find(g, M.VAR, name="n", prototype=True)
    assert len(params) == 1
    use = [n for n in find(g, M.USE, name="n")]
    assert len(use) == 1 and ref(g, use[0]) == params[0]


def test_return_type_bounds_are_nodes_of_the_function(tmp_path):
    g = graph_of(tmp_path, """\
        static int data[3][4];
        int (*row(int i))[4] { return &data[i]; }
        """)
    func = one(g, M.FUNC, name="row")
    sizes = [v for v, d in out(g, func, M.AST) if d["role"] == "size"]
    assert [g.nodes[s]["line"] for s in sizes] == [2]


# -- rejections at Clang's place -----------------------------------------------------------------
def analyze(tmp_path, text, gnu=True, name="t.c"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    unit = analyze_c_unit(path, include_dirs=[tmp_path], root=tmp_path, gnu_extensions=gnu)
    return build_c_graph(unit, root=tmp_path)


@pytest.mark.parametrize("text, gnu, place", [
    ("int a = 10ulu;\n", True, ":1:11:"),
    ("double a = 0x1.8;\n", True, ":1:17:"),
    ("int c = 089;\n", True, ":1:10:"),
    ("char c = '\\x100';\n", True, ":1:11:"),
    ("int w = L'ab';\n", True, ":1:9:"),
    ("char a = '\\e';\n", False, ":1:11:"),
    ("long long long x;\n", True, ":1:11:"),
    ("inline int d4;\n", True, ":1:1:"),
    ("struct S { int x; } int y;\n", True, ":1:20:"),
    ("int c = u8'a';\n", True, ":1:9:"),
    ("void f(void) { g(); }\n", False, ":1:16:"),
    ("_Static_assert(0, \"no\");\n", True, ":1:16:"),
    ("int a[-1];\n", True, ":1:7:"),
    ("int f(int x, int y) { switch (x) { case y: return 1; } return 0; }\n", True, ":1:41:"),
    ("void f(int x) { switch (x) { default: ; default: ; } }\n", True, ":1:30:"),
    ("void f(int x) { switch (x) { case 1: ; case 2: ; case 1: ; } }\n", True, ":1:55:"),
    ("typedef int T;\ntypedef long T;\n", True, ":2:14:"),
    ("void v(void);\nint f(int c) { return c ? v() : 1; }\n", True, ":2:23:"),
    ("void f(void) { return 1; }\n", False, ":1:16:"),
    ("void *f(void *p) { return p + 1; }\n", False, ":1:29:"),
    ("enum e;\nint x;\n", False, ":1:6:"),
    ("#define HAS(x) defined(x)\n#define A 1\n#if HAS(A)\n#endif\nint x;\n", True, ":3:9:"),
    ("#define M(x) x\nint a = M((1, 2);\n", True, ":2:9:"),
])
def test_rejected_where_clang_reports(tmp_path, text, gnu, place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu)
    assert place in str(error.value), str(error.value)


@pytest.mark.parametrize("text", [
    "#define X 1\n#define X 2\nint f(void) { return X; }\n",      # GNU cpp: a pedwarn, not an error
    "#ifdef A junk\n#endif\nint x;\n",
    "_Static_assert(1);\nint x;\n",
    "double d = 1.0q;\nint i = 1wb;\n",
    "char c = '\\e';\n",
    "void f(void) { g(); }\n",                                         # an implicit declaration (lenient tier)
    "typedef struct s s;\nstruct s { struct s1 { int s; } s; } s2;\n",
])
def test_accepted_in_gnu_mode(tmp_path, text):
    analyze(tmp_path, text, True)


# -- the orchestrator's rulings (audit4, second pass) ---------------------------------------------
@pytest.mark.parametrize("text, place", [
    ("void f(void) { return 1; }\n", ":1:16:"),                       # ext_return_has_expr: DefaultError
    ("int f(void) { return; }\n", ":1:15:"),                          # ext_return_missing_expr: DefaultError
    ("enum { C = undeclared };\n", ":1:12:"),                         # an undeclared identifier: an error
    ("extern __declspec(dllimport) int f(void);\n", ":1:8:"),
    ("typedef Byte FAR Bytef;\n", ":1:9:"),                           # unknown type name 'Byte'
])
def test_gnu_mode_rejects_what_clang_rejects_by_default(tmp_path, text, place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, True)
    assert place in str(error.value), str(error.value)


@pytest.mark.parametrize("text, place", [
    ('_Static_assert(0, "no");\nint x = ;\n', ":1:16:"),           # a constraint error before a syntax error
    ("int a[-1];\nvoid f(void) { int y = 1 +; }\n", ":1:7:"),
    ("void f(int x) { switch (x) { case 1: ; case 1: ; } }\nint g(void) { return 1 2; }\n", ":1:45:"),
    ('int x = ;\n_Static_assert(0, "no");\n', ":1:9:"),            # a syntax error before a constraint error
    ("int f(void) { int y = 1 +; }\nvoid g(void) { return 1; }\n", ":1:26:"),
])
def test_errors_in_the_order_of_the_text(tmp_path, text, place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, True)
    assert place in str(error.value), str(error.value)


def test_noreturn_in_the_middle_of_a_condition_ends_the_flow(tmp_path):
    g = graph_of(tmp_path, """\
        _Noreturn void die(void);
        int c(void); void s(void);
        void f(void) { if (die(), c()) s(); s(); }
        """)
    sel = one(g, M.SEL, type="if")
    assert [d["branch"] for _, d in out(g, sel, M.CFG)] == [M.NORETURN]


def test_generic_selection_marks_the_selected_association(tmp_path):
    g = graph_of(tmp_path, """\
        int a_f(void); int b_f(void);
        int main(void) { const int a = 1; return _Generic(a, int: a_f, const int: b_f)(); }
        """)
    generic = one(g, M.OPE, type="Generic")
    chosen = [(d["association"], d["selected"]) for _, d in out(g, generic, M.AST) if d["role"] == "value"]
    assert chosen == [("int", True), ("const int", False)]
