"""Regressions for the fifth independent audit of the C analysis (2026-12-11, docs/specs/c-property-graph-spec.md
§12.18): Clang's folding in the CFG and in case values, the dataflow over the reachable cfg only, the constant
value of shifts, GNU designators, error places and order, the strict preprocessor, the cache key and its
dependencies."""
import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph, validate_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import find, graph_of, one, out


def calls_reached(g):
    """The names of the calls whose statement Entry reaches through the cfg."""
    entry = one(g, M.ENTRY)
    seen, stack = {entry}, [entry]
    while stack:
        for v, _ in out(g, stack.pop(), M.CFG):
            if v not in seen:
                seen.add(v)
                stack.append(v)
    def in_cfg(n):
        return any(e["layer"] == M.CFG for *_, e in g.in_edges(n, data=True)) or \
            any(e["layer"] == M.CFG for *_, e in g.out_edges(n, data=True))

    names = set()
    for n, d in g.nodes(data=True):
        if d["kind"] == M.CALL:
            stmt = n
            while not in_cfg(stmt):     # (the statement the call is in)
                parents = [u for u, _, e in g.in_edges(stmt, data=True) if e["layer"] == M.AST]
                if not parents:
                    break
                stmt = parents[0]
            if stmt in seen:
                names.add(d["callee_name"])
    return names


# -- 1. Clang's folding: CFG pruning, constant switch, case values (checked against clang's DumpCFG) -------
def test_conditions_clang_folds_prune_the_branch(tmp_path):
    g = graph_of(tmp_path, """\
        int s1(void); int s2(void); int s3(void); int s4(void); int s5(void); int s6(void); int s7(void);
        int s8(void); int s9(void); int s10(void); int s11(void); int s12(void); int s13(void); int s14(void);
        int s15(void); int s16(void); int s17(void); int s18(void); int s19(void); int s20(void);
        int g; const int gk = 0; const int arr[2] = { 0, 1 }; const volatile int cv = 0;
        void t(int p)
        {
            const int k = 0;
            static const int sk = 1;
            int x = 0;
            if (k) s1(); else s2();
            if (sk) s3(); else s4();
            if ("s") s5(); else s6();
            if (&g) s7(); else s8();
            if (&x) s9(); else s10();
            if (arr[0]) s11(); else s12();
            if ((s1(), 0)) s13(); else s14();
            if (p * 0) s15(); else s16();
            if (cv) s17(); else s18();
            while (gk) s19();
            if (p < 2 && p > 5) s20();
        }
        """)
    validate_graph(g)
    reached = calls_reached(g)
    for name in ("s2", "s3", "s5", "s7", "s9", "s10", "s12", "s14", "s16", "s17", "s18"):
        assert name in reached, name
    for name in ("s4", "s6", "s8", "s11", "s13", "s15", "s19", "s20"):
        assert name not in reached, name


def test_switch_on_a_constant_goes_to_the_folded_case(tmp_path):
    g = graph_of(tmp_path, """\
        int s1(void); int s2(void); int s3(void);
        void t(void)
        {
            const int k = 2;
            switch (2) { case k: s1(); break; default: s2(); }
            s3();
        }
        """)
    case = one(g, M.SEL, type="case")
    assert g.nodes[case]["value"] == 2
    reached = calls_reached(g)
    assert "s1" in reached and "s2" not in reached and "s3" in reached


def test_duplicate_case_sees_const_objects(tmp_path):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, "void f(int a) {\n  const int k = 2;\n  switch (a) { case k: ; case 2: ; }\n}\n")
    assert ":3:31:" in str(error.value), str(error.value)


def test_folded_enumerator_and_case_values(tmp_path):
    g = analyze(tmp_path, "const int k = 3;\nenum { A = k + 1 };\n"
                          "void f(int a) { const int j = 2; switch (a) { case j: ; } }\n")
    assert g.nodes[one(g, M.VAR, name="A")]["value"] == 4
    assert g.nodes[one(g, M.SEL, type="case")]["value"] == 2


# -- 2. the dataflow over the reachable cfg ---------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "int d1(void); int d2(void); void u(int);\nvoid t(void) {\n  int x = d1();\n  if (0) { x = d2(); }\n  u(x);\n}\n",
    "_Noreturn void die(void); int d1(void); int d2(void); int d3(void); int s(void); void u(int);\n"
    "void t(int p) {\n  int x = d1();\n  if (s()) goto L;\n  return;\n  x = d2();\nL:\n  u(x);\n"
    "  if (p) { die(); x = d3(); }\n  u(x);\n}\n",
    "int d1(void); int d2(void); void u(int);\nvoid t(void) {\n  int x = d1();\n  int y = ({ goto skip; 1; });\n"
    "  x = d2();\nskip:\n  u(x);\n  (void)y;\n}\n",
])
def test_definitions_in_unreachable_statements_reach_no_use(tmp_path, text):
    g = analyze(tmp_path, text)
    validate_graph(g)
    for u, v, d in g.edges(data=True):
        if d["layer"] == M.DFG and g.nodes[d["var"]]["name"] == "x":
            assert g.nodes[u]["line"] == 3, (g.nodes[u], g.nodes[v])     # only `int x = d1();` reaches


# -- 10. shifts and overflow in integer constant expressions (Clang's values) -----------------------------
def test_shift_and_overflow_values_follow_clang(tmp_path):
    g = analyze(tmp_path, "enum { A = 1 << 31, B = 1 << 32, C = 1 << -1, D = 5 >> -1, E = 0x7fffffff + 1,"
                          " F = -1 >> 40, G = (-2147483647 - 1) / -1 };\n")
    values = {n: g.nodes[one(g, M.VAR, name=n)]["value"] for n in "ABCDEFG"}
    assert values == {"A": -2147483648, "B": -2147483648, "C": 0, "D": 10, "E": -2147483648, "F": -1,
                      "G": -2147483648}


def analyze(tmp_path, text, gnu=True, name="t.c", lenient=False):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    unit = analyze_c_unit(path, include_dirs=[tmp_path], root=tmp_path, gnu_extensions=gnu, lenient=lenient)
    return build_c_graph(unit, root=tmp_path)


# -- 3. GNU designators: `[1] 2` and `y: 1` ----------------------------------------------------------------
def test_gnu_designators_are_designators(tmp_path):
    g = analyze(tmp_path, "struct P { int x, y; };\nint g(void);\n"
                          "int f(void) { struct P p = { y: g(), x: 2 }; int a[3] = { [1] g() }; return p.x + a[1]; }\n")
    validate_graph(g)
    written = analyze(tmp_path, "struct P { int x, y; };\nint g(void);\n"
                                "int f(void) { struct P p = { .y = g(), .x = 2 }; int a[3] = { [1] = g() }; "
                                "return p.x + a[1]; }\n", name="u.c")
    kinds = sorted((d["kind"], d.get("type")) for _, d in g.nodes(data=True) if d["kind"] == M.INIT)
    assert kinds == sorted((d["kind"], d.get("type")) for _, d in written.nodes(data=True) if d["kind"] == M.INIT)
    # the field designator of `y:` is at the name (Clang's FieldLoc with GNU syntax)
    fields = sorted((d["line"], d["col"]) for _, d in g.nodes(data=True) if d["kind"] == M.INIT and d.get("type") == "field")
    assert fields == [(3, 30), (3, 38)]


@pytest.mark.parametrize("text, place", [
    ("int a[3] = { [1] 2 };\n", ":1:18:"),
    ("struct P { int x, y; };\nstruct P p = { y: 1, x: 2 };\n", ":2:16:"),
    ("struct P { int x, y; };\nstruct P p = { y: 1 };\nint a[3] = { [1] 2 };\n", ":2:16:"),
    ("int a[4] = { [1 ... 2] 2 };\n", ":1:17:"),
])
def test_gnu_designators_rejected_in_strict_mode_at_clangs_place(tmp_path, text, place):
    analyze(tmp_path, text, gnu=True)
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu=False)
    assert place in str(error.value), str(error.value)


def test_a_second_designator_still_needs_the_equal_sign(tmp_path):
    with pytest.raises(ValueError):
        analyze(tmp_path, "int a[2][2] = { [1][0] 2 };\n")
    with pytest.raises(ValueError):
        analyze(tmp_path, "struct P { int x; } p = { .x 1 };\n")


# -- 4. `[*]` where Clang reports it ----------------------------------------------------------------------
@pytest.mark.parametrize("text, place, message", [
    ("int x[*];\n", ":1:6:", "star modifier used outside of function prototype"),
    ("void f(int n) { int (*p)[*]; }\n", ":1:25:", "star modifier used outside of function prototype"),
    ("void f(int a[*]) {\n  (void)a;\n}\n", ":1:12:", "variable length array must be bound in function definition"),
    ("void g(int a[*]);\nvoid f(int b[*][3]) { }\n", ":2:12:", "variable length array must be bound"),
    ("void f(int [*]) {}\n", ":1:12:", "variable length array must be bound"),
    ("void h(int n, int (*q)[*]) {}\n", ":1:21:", "variable length array must be bound"),
])
def test_star_array_errors_at_clangs_place(tmp_path, text, place, message):
    for gnu in (True, False):
        with pytest.raises(ValueError) as error:
            analyze(tmp_path, text, gnu=gnu)
        # (strict: `int [*]` is first an unnamed parameter, C23, at the same place - as clang -pedantic-errors)
        assert place in str(error.value) and (message in str(error.value) or not gnu), str(error.value)


def test_star_in_a_nested_prototype_of_a_definition_is_accepted(tmp_path):
    analyze(tmp_path, "void g(int (*fp)(int a[*])) {}\n")


# -- 5. K&R parameters that are not declared ----------------------------------------------------------------
@pytest.mark.parametrize("text, place", [
    ("f(a, b) char *b; { return a + *b; }\n", ":1:3:"),
    ("f(a, b) char *a; { return *a + b; }\n", ":1:6:"),
    ("f(a, b) struct { int x; } *b; { return a + b->x; }\n", ":1:3:"),
    ("int f(a, b) char *b; { return a + *b; }\n", ":1:7:"),
])
def test_undeclared_kr_parameter_is_the_first_error(tmp_path, text, place):
    for gnu in (True, False):
        for lenient in ((False, True) if not gnu else (False,)):
            with pytest.raises(ValueError) as error:
                analyze(tmp_path, text, gnu=gnu, lenient=lenient)
            assert place in str(error.value) and "was not declared" in str(error.value), str(error.value)


def test_implicit_int_kr_definition_with_every_parameter_declared(tmp_path):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, "f(a, b) int a, b; { return a + b; }\n")
    assert ":1:1:" in str(error.value) and "type specifier missing" in str(error.value)


def test_undeclared_kr_parameter_var_is_at_its_name(tmp_path):
    g = analyze(tmp_path, "f(a, b) char *b; { return a + *b; }\nint g(c, d) char *d; { return c + *d; }\n",
                lenient=True)
    params = sorted((d["name"], d["line"], d["col"]) for _, d in g.nodes(data=True) if d.get("role") == "param")
    assert params == [("a", 1, 3), ("b", 1, 15), ("c", 2, 7), ("d", 2, 19)]


# -- 6. the strict preprocessor is clang -pedantic-errors ----------------------------------------------------
@pytest.mark.parametrize("text", [
    "#if 'ab' == 0x6162\nint m = 1;\n#endif\nint b;\n",            # multi-character constant: a warning
    "#if 'abcde'\n#endif\nint b;\n",                                # too long: a warning in both
    "#if 0x7fffffffffffffff + 1 < 0\nint w = 1;\n#endif\nint b;\n",  # overflow: GCC pedwarn, Clang warning
    "#if (-0x7fffffffffffffff - 1) / -1\n#endif\nint b;\n",
    "#if 1 << 63\n#endif\nint b;\n",
    "#if 0 && (1, 2)\n#endif\nint b;\n",                            # a comma not evaluated
    "#if 0\n'a\n#endif\nint b;\n",                                   # unterminated in a skipped group
])
def test_strict_preprocessor_accepts_what_clang_pedantic_accepts(tmp_path, text):
    analyze(tmp_path, text, gnu=False)
    analyze(tmp_path, text, gnu=True)


@pytest.mark.parametrize("text, place", [
    ("#if (1, 2)\n#endif\nint b;\n", ":1:7:"),                  # comma operator in operand of #if
    ("#if 1, 2\n#endif\nint b;\n", ":1:6:"),                    # Clang: expected end of line
    ("#if '\\777'\n#endif\nint b;\n", ":1:6:"),                 # escapes: at the backslash
    ("#if '\\q'\n#endif\nint b;\n", ":1:6:"),
    ("#if L'ab'\n#endif\nint b;\n", ":1:5:"),                    # wide multi-character: a Clang error
    ("#undef __FILE__\nint b;\n", ":1:8:"),                      # undefining builtin macro
    ("#undef __STDC_VERSION__\nint b;\n", ":1:8:"),
    ("#define $x 1\nint b;\n", ":1:9:"),                         # '$' in a directive's identifier
    ("#define P(a, b) a ## b\nint P(x, +);\n", ":2:5:"),          # a bad paste: at the invocation
    ("#define H(x) #y\nint b;\n", ":1:15:"),                     # '#' not followed by a parameter
    ('#if __has_include "x.h"\n#endif\nint b;\n', ":1:18:"),
])
def test_strict_preprocessor_rejects_where_clang_pedantic_does(tmp_path, text, place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu=False)
    assert place in str(error.value), str(error.value)


@pytest.mark.parametrize("text, place", [
    ("#define P(a, b) a ## b\nint P(x, +);\n", ":2:5:"),          # GCC rejects too: Clang's place (spec §3)
    ("#define H(x) #y\nint b;\n", ":1:15:"),
    ('#if __has_include "x.h"\n#endif\nint b;\n', ":1:18:"),
])
def test_gnu_preprocessor_both_reject_at_clangs_place(tmp_path, text, place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu=True)
    assert place in str(error.value), str(error.value)


# -- 7. the first error in the order of the text -------------------------------------------------------------
@pytest.mark.parametrize("text, place", [
    ("#define m(a) a\nint x = 1 +;\nint y = m(1, 2);\n", ":2:12:"),     # syntax error before a macro error
    ("#define m(a) a\nint a[-1];\nint y = m(1, 2);\n", ":2:7:"),        # constraint error before it
    ("#define m(a) a\nint y = m(1, 2);\nint x = 1 +;\n", ":2:"),         # the macro error first
])
def test_errors_of_preprocessing_and_parsing_in_text_order(tmp_path, text, place):
    for gnu in (True, False):
        with pytest.raises(ValueError) as error:
            analyze(tmp_path, text, gnu=gnu)
        assert place in str(error.value), str(error.value)


@pytest.mark.parametrize("text, place", [
    ("int g;\ntypeof(g) a;\n", ":2:11:"),          # strict: typeof is an identifier, the declarator is K&R
    ("foo(g) a;\nint b;\n", ":1:8:"),
    ("x = 1 +;\n", ":1:1:"),                         # the missing type at the declarator's end, then the rest
    ("(*hp)();\nint b;\n", ":1:3:"),                 # at the declarator's name
    ("*p;\nint b;\n", ":1:2:"),
])
def test_implicit_int_reported_when_the_declarator_ends(tmp_path, text, place):
    for gnu in ((False,) if "typeof" in text else (True, False)):
        with pytest.raises(ValueError) as error:
            analyze(tmp_path, text, gnu=gnu)
        assert place in str(error.value), (gnu, str(error.value))


# -- the orchestrator's rulings on audit5 ----------------------------------------------------------------------
def test_implicit_call_refers_to_an_implicit_func(tmp_path):
    for tolerant in (False, True):
        path = tmp_path / "i.c"
        path.write_text("int a(void) { return nowhere(1); }\nint b(void) { return nowhere(2); }\n",
                        encoding="utf-8", newline="\n")
        unit = analyze_c_unit(path, root=tmp_path, lenient=not tolerant, tolerant=tolerant)
        g = build_c_graph(unit, root=tmp_path)
        func = one(g, M.FUNC, name="nowhere")
        data = g.nodes[func]
        assert (data["implicit"], data["is_definition"], data["line"], data["col"]) == (True, False, 1, 22)
        for call in find(g, M.CALL, callee_name="nowhere"):
            assert g.nodes[call]["resolved"] == "implicit"
            assert out(g, call, M.CALL_LAYER) == [(func, {"layer": "call", "certainty": "direct"})]
        assert not find(g, M.UNRESOLVED)


@pytest.mark.parametrize("text, gnu_place", [
    ("int x = 1 +;\n#define F(a,...) #__VA_OPT__(a)\nint y;\n", ":1:12:"),      # syntax error first (clang's)
    ("#define F(a,...) #__VA_OPT__(a)\nint x = 1 +;\nint y;\n", ":1:16:"),      # GCC's preprocessing error
])
def test_gcc_only_preprocessing_error_in_text_order(tmp_path, text, gnu_place):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu=True)
    assert gnu_place in str(error.value), str(error.value)


def test_strict_stringifies_va_opt(tmp_path):
    g = analyze(tmp_path, '#define F(a,...) #__VA_OPT__(a x)\nconst char *s = F(1, 2);\nconst char *t = F(1,);\n',
                gnu=False)
    assert sorted(d["text"] for _, d in g.nodes(data=True) if d["kind"] == M.STR) == ['""', '"1 x"']


def test_implicit_declarations_one_per_block_like_clang(tmp_path):
    g = analyze(tmp_path, "int a(void) { return h(1) + h(2); }\nint b(void) { return h(3); }\n"
                          "int h(int x) { return x; }\nint c(void) { { return z(1); } }\nint d(void) { return z(2); }\n",
                lenient=True)
    h, z = g.nodes[one(g, M.FUNC, name="h")], g.nodes[one(g, M.FUNC, name="z")]
    assert [(p["line"], p["col"]) for p in h["implicit_at"]] == [(1, 22), (2, 22)]      # clang's warnings
    assert not h.get("implicit") and z["implicit"] is True
    assert [(p["line"], p["col"]) for p in z["implicit_at"]] == [(4, 24), (5, 22)]


@pytest.mark.parametrize("text, place", [
    ("int f(void) a;\nint b;\n", ":1:13:"),          # expected function body after function declarator
    ("int f(x) a;\nint b;\n", ":1:10:"),
    ("x int y;\n", ":1:1:"),                         # unknown type name 'x'
])
def test_file_scope_declarator_errors_at_clangs_place(tmp_path, text, place):
    for gnu in (True, False):
        with pytest.raises(ValueError) as error:
            analyze(tmp_path, text, gnu=gnu)
        assert place in str(error.value), (gnu, str(error.value))
