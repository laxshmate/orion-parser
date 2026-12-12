"""Regressions for the sixth independent audit of the C analysis (2026-12-11, docs/specs/c-property-graph-spec.md
§12.19): C23 attributes, the strict mode's predefined macros, error places and Clang's order of processing,
implicit declarations' scopes, statement expressions in conditions, noreturn per mode, declarations that begin
with attributes, and build_project's options."""
import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.graph.project import build_project
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_audit5 import calls_reached
from test_c_builder import one


def analyze(tmp_path, text, gnu=True, lenient=False, name="a.c"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=gnu, lenient=lenient), root=tmp_path)


def error_of(tmp_path, text, gnu=True, lenient=False):
    with pytest.raises(ValueError) as error:
        analyze(tmp_path, text, gnu=gnu, lenient=lenient)
    return str(error.value)


# -- R7: C23 attributes ----------------------------------------------------------------------------------------
def test_c23_attributes_are_kept_like_gnu_ones(tmp_path):
    g = analyze(tmp_path, "[[deprecated]] int old_api(void);\n[[noreturn]] void die(void);\n"
                          "[[gnu::unused]] static int counter [[maybe_unused]];\n"
                          "int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; case 2: return x; } return 0; }\n")
    assert g.nodes[one(g, M.FUNC, name="old_api")]["attributes"] == ["deprecated"]
    assert g.nodes[one(g, M.FUNC, name="die")]["noreturn"] is True
    assert g.nodes[one(g, M.VAR, name="counter")]["attributes"] == ["maybe_unused", "unused"]


@pytest.mark.parametrize("text, gnu_place, strict_place", [
    ("int [[maybe_unused]] x;\n", ":1:7:", ":1:5:"),                    # cannot be applied to types
    ("static [[maybe_unused]] int x;\n", ":1:8:", ":1:8:"),             # an attribute list cannot appear here
    ("int g[2]; int f(void) { return g[[0]]; }\n", ":1:33:", ":1:33:"),
    ("int f(int x) { [[fallthrough]]; return x; }\n", ":1:18:", ":1:16:"),   # outside switch
    ("int f(int x) { switch (x) { case 1: x++; [[fallthrough]]; } return 0; }\n", ":1:42:", ":1:42:"),
    ("int f(int x) { [[maybe_unused]] x++; return x; }\n", ":1:18:", ":1:16:"),
    ("[[maybe_unused]] struct S { int a; };\n", ":1:24:", ":1:1:"),       # misplaced attributes
    ("[[maybe_unused(1)]] int x;\n", ":1:15:", ":1:1:"),
    ("[[noreturn]] int x;\n", ":1:3:", ":1:1:"),
    ("_Static_assert(1, \"\") [[deprecated]];\n", ":1:22:", ":1:22:"),
])
def test_c23_attribute_errors_at_clangs_place(tmp_path, text, gnu_place, strict_place):
    assert gnu_place in error_of(tmp_path, text, gnu=True)
    assert strict_place in error_of(tmp_path, text, gnu=False)


# -- R9: the strict mode's macros are Clang's --------------------------------------------------------------------
def test_strict_mode_defines_what_clang_defines(tmp_path):
    text = ('const char *here = __FILE_NAME__;\n_Static_assert(__GNUC__ == 4 && __clang_major__ == 18, "");\n'
            "#if !__has_feature(c_atomic) || !__is_identifier(foo) || __has_c_attribute(fallthrough) != 201910L\n"
            "#error no\n#endif\n#ifdef __STDC_IEC_559__\n#error stdc-predef.h\n#endif\n")
    analyze(tmp_path, text, gnu=False)
    assert ":1:20:" in error_of(tmp_path, text, gnu=True)        # GCC 11 has no __FILE_NAME__


# -- R22, R24, R25, R26, R27 and the macro-argument places -----------------------------------------------------
@pytest.mark.parametrize("text, place", [
    ("int add(a, b)\n{\n  return a + b;\n}\n", ":1:12:"),            # the last undeclared K&R parameter
    ("int a = 1 \\ + 2;\n", ":1:10:"),                               # a stray backslash: expected ';' after `1`
    ("int f(void) { \\ return 0; }\n", ":1:15:"),
    ('#pragma GCC error "no"\nint x;\n', ":1:13:"),
    ("#define F(a) a\nint x = F(1, 2) ;\n", ":2:14:"),               # too many arguments: the first extra one
    ("#if foo(1)\n#endif\nint x;\n", ":1:5:"),                       # function-like macro not defined
])
def test_error_places_both_modes(tmp_path, text, place):
    for gnu in (True, False):
        assert place in error_of(tmp_path, text, gnu=gnu), gnu


@pytest.mark.parametrize("text, place", [
    ("#define X(a) a\nint b = X(\n#ifdef Q\n1\n#else\n2\n#endif\n);\n", ":3:2:"),
    ('#define LOG(fmt, ...) printf(fmt, __VA_ARGS__)\nint printf(const char *, ...);\nvoid f(void) { LOG("x"); }\n',
     ":3:23:"),                                                     # the macro's error before the parser's
    ("#ifdef A\n#elifdef B\n#endif\nint x;\n", ":2:2:"),
])
def test_strict_preprocessing_places(tmp_path, text, place):
    assert place in error_of(tmp_path, text, gnu=False)


# -- R28: implicit declarations in the innermost compound statement --------------------------------------------
def test_implicit_declarations_seen_by_inner_blocks(tmp_path):
    g = analyze(tmp_path, "int t1(int x) {\n  if (x) undeclared_a(x);\n  { undeclared_a(2); }\n"
                          "  for (int i = alpha(x); i < 3; i++) alpha(i);\n  alpha(9);\n"
                          "  switch (eps(1)) { case 1: eps(2); }\n"
                          "  return ({ int r = delta(1); r; }) + delta(2);\n}\n", lenient=True)
    places = {name: [(p["line"], p["col"]) for p in g.nodes[one(g, M.FUNC, name=name)]["implicit_at"]]
              for name in ("undeclared_a", "alpha", "eps", "delta")}
    assert places == {"undeclared_a": [(2, 10)], "alpha": [(4, 16)], "eps": [(6, 11)], "delta": [(7, 21), (7, 39)]}


# -- R29: statement expressions in conditions, folded like Clang's evaluator (DumpCFG) -------------------------
@pytest.mark.parametrize("condition, folded", [
    ("({ s0(); 0; })", False), ("({ s0(); 1; })", True), ("({ x; 0; })", False), ("({ const int k = 0; k; })", False),
    ("({ for (;;) break; 0; })", False), ("({ if (1) s0(); 0; })", False), ("({ int k; 0; })", False),
    ("({ switch (1) { case 1: break; } 0; })", False), ("({ int k = 3; k - 3; })", None),
    ("({ static int q = 1; 0; })", None), ("({ int k = x; 0; })", None), ("({ if (x) s0(); 0; })", None),
    ("({ L: 0; })", None),
    ("({ switch (3) { case 1: if (x) { case 3: s0(); } } 0; })", False),          # a case label inside an `if`
    ("({ switch (3) { case 1: for (int i = 0; i < 2; i++) { case 3: s0(); } } 0; })", None),
    ("({ switch (3) { case 1: do { case 3: s0(); } while (0); } 0; })", False),
    ("({ switch (4) { case 1: { default: s0(); } } 0; })", False),
    ("({ int k = 0; switch (1) { case 1: k = 1; } 0; })", None),                 # an own object changed
    ("({ int k = 0; x = k; 0; })", None), ("({ int k = 1; k ? 0 : 1; })", None),
    # (audit9 N: clang 18's DumpCFG keeps both branches - `k` is destroyed at the end of the block after the side
    # effect `x = k`, and the destruction fails: c_constant._end_scope)
    ("({ const int k = 0; x = k; 0; })", None),
])
def test_statement_expression_conditions(tmp_path, condition, folded):
    g = analyze(tmp_path, f"int s0(void); int s1(void); int s2(void);\nvoid t(int x) {{ if ({condition}) s1(); "
                          f"else s2(); }}\n")
    reached = calls_reached(g)
    assert ("s1" in reached, "s2" in reached) == {True: (True, False), False: (False, True), None: (True, True)}[folded]


# -- R30: noreturn per mode -------------------------------------------------------------------------------------
def test_lenient_library_functions_return(tmp_path):
    text = "int s1(void);\nvoid exit(int);\nint t(int x) { if (x) exit(1); s1(); return abort(); }\n"
    lenient = analyze(tmp_path, text, lenient=True)
    assert "s1" in calls_reached(lenient) and not lenient.nodes[one(lenient, M.CALL, callee_name="exit")].get(
        "noreturn")
    gnu = analyze(tmp_path, text.replace("return abort();", "return 0;"))
    assert gnu.nodes[one(gnu, M.CALL, callee_name="exit")]["noreturn"] is True


# -- R31: a declaration that starts with attributes begins at them ---------------------------------------------
def test_definition_begins_at_its_attributes(tmp_path):
    g = analyze(tmp_path, "int printf(const char *, ...);\n__attribute__((format(printf, 1, 2)))\n"
                          "int say(const char *fmt, ...) { (void)fmt; return 0; }\n")
    assert g.nodes[one(g, M.FUNC, name="say")]["line"] == 2


# -- R33: build_project passes every option ---------------------------------------------------------------------
def test_build_project_strict_and_gnu(tmp_path):
    (tmp_path / "a.c").write_text("int f(void) { return ({ 1; }); }\n", encoding="utf-8", newline="\n")
    strict = build_project(tmp_path, use_cache=True, cache_dir=tmp_path / "cache", gnu_extensions=False)
    assert strict.graph["units"][0].get("error")                    # a statement expression: rejected
    gnu = build_project(tmp_path, use_cache=True, cache_dir=tmp_path / "cache", gnu_extensions=True)
    assert not gnu.graph["units"][0].get("error")
    again = build_project(tmp_path, use_cache=True, cache_dir=tmp_path / "cache", gnu_extensions=False,
                          lenient=True)
    assert again.graph["units"][0].get("error")                     # not the GNU entry of the cache
    with pytest.raises(TypeError):
        build_project(tmp_path, use_cache=False, no_such_option=True)
