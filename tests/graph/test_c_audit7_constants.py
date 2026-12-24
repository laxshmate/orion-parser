"""Regressions for the seventh independent audit of the C analysis, constant evaluation (2026-12-11,
docs/specs/c-property-graph-spec.md §12.15, §12.20): pointer differences and comparisons folded in integer constant
expressions, the sizes of compound literals, the builtins Clang's evaluator computes, vector_size / mode types,
tentative array definitions.  Values and places are clang 18.1.8's (`-std=c17 -fgnu-keywords` and
`-std=c17 -pedantic-errors`, x86_64-linux-gnu), checked here by hand; tests/conformance/c_pedantic/a7_* and
c_cases/a7_* compare the same files with clang mechanically."""
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_audit5 import calls_reached
from test_c_builder import graph_of, one, var

_TRIPLES = {"arm": "arm-linux-musleabi", "aarch64": "aarch64-linux-gnu"}


def values(g):
    return {d["name"]: d.get("value") for _, d in g.nodes(data=True) if d.get("role") == "enumerator"}


def first_error(tmp_path, text, gnu=True):
    """Orion's first error as ``line:col: message`` (None if it accepts), in GNU or strict mode."""
    path = tmp_path / ("g.c" if gnu else "s.c")
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    try:
        build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=gnu), root=tmp_path)
    except Exception as error:      # noqa: BLE001 - the message is checked
        return str(error).splitlines()[0].split(".c:", 1)[-1]
    return None


# -- R1: addresses in integer constant expressions ----------------------------------------------------------------
def test_pointer_difference_and_comparison_are_folded(tmp_path):
    text = """\
        int arr[10];
        struct S { char c; int a[4]; } gs;
        static const int m[2][3] = { { 1, 2, 3 }, { 4, 5, 6 } };
        enum { D = &arr[5] - &arr[1], E1 = (char *)&gs.a[2] - (char *)&gs, E2 = &arr[3] > &arr[1],
               E3 = &arr[0] == arr, E4 = &arr[10] - &arr[0], E5 = &m[1][2] - &m[0][0], E6 = m[1][2],
               E7 = (char *)&arr[1] - (char *)&arr[0], E8 = !!&gs };
        char b1[&arr[7] - &arr[2]];
        """
    g = graph_of(tmp_path, text)
    assert values(g) == {"D": 4, "E1": 12, "E2": 1, "E3": 1, "E4": 10, "E5": 5, "E6": 6, "E7": 4, "E8": 1}
    assert g.nodes[var(g, "b1")]["array_lengths"] == [5]
    # strict: folding is an extension, reported at the start of the expression (clang: 4:12)
    assert first_error(tmp_path, text, gnu=False) == \
        "4:12: expression is not an integer constant expression; folding it to a constant is a GNU extension"


@pytest.mark.parametrize("text, place", [
    ("int a1[4], a2[4];\nenum { X = &a2[0] - &a1[0] };\n", "2:19"),        # two objects: at the operator
    ("int a1[4], a2[4];\nenum { X = &a2[0] < &a1[0] };\n", "2:12"),        # unspecified: at the start
    ("int g;\nenum { X = (long)&g };\n", "2:12"),                         # an address, not an integer
    ("int arr[10];\nenum { X = (long)&arr[3] - (long)&arr[1] };\n", "2:12"),
    ("int g;\nenum { X = 1 + ((long)&g == (long)&g) };\n", "2:26"),       # integers holding addresses: at `==`
    ("int g;\nenum { X = !(int)&g };\n", "2:13"),                         # a narrowing cast of an address
    ("enum { X = &\"abc\"[2] - &\"abc\"[0] };\n", "1:22"),               # two string literals
    ("enum { X = *(unsigned char *)\"abc\" };\n", "1:12"),               # a read through another type
    ("int g[4];\nenum { X = &g[1] + 5 > &g[0] };\n", "2:22"),             # past the object
    ("int a1[4], a2[4];\nenum { X = &a1[4] == &a2[0] };\n", "2:12"),       # one past the end of another
    ("int x;\nenum { H = __builtin_choose_expr(0, 5, x) };\n", "2:12"),   # the read is the ChooseExpr's
    ("int x;\nenum { H = 1 + (x) };\n", "2:16"),                          # a parenthesized read: at its `(`
])
def test_not_folded_forms_are_reported_where_clang_reports(tmp_path, text, place):
    for gnu in (True, False):
        found = first_error(tmp_path, text, gnu)
        assert found is not None and found.startswith(place + ": expression is not an integer constant"), found


def test_folded_forms_without_ice(tmp_path):
    text = """\
        int g;
        void fn(void);
        const int k = 4;
        enum { A = "abc"[1], B = *"abc", C = fn != 0, D = (int){ 3 } + 1, E = ((const int[]){ 3, 4 })[1],
               F = 1 + k };
        """
    assert values(graph_of(tmp_path, text)) == {"A": 98, "B": 97, "C": 1, "D": 4, "E": 4, "F": 5}
    assert first_error(tmp_path, text, gnu=False).startswith("4:12: expression is not an integer constant")


# -- R2: compound literals -----------------------------------------------------------------------------------------
def test_sizeof_compound_literal_of_unknown_length(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int a; double d; };
        enum {
          Z1 = sizeof (char[]){ "abc" }, Z4 = sizeof((int[]){ [9] = 1 }), Z6 = sizeof(__typeof__((int[]){ 1, 2 })),
          Z7 = sizeof((char[][3]){ "ab", "cd" }), Z8 = sizeof((int[][2]){ 1, 2, 3 }),
          Z9 = sizeof((int[][2]){ [1][1] = 5, 6 }), Z10 = sizeof((struct S[]){ 1, 2.0, 3 }),
          Z12 = sizeof((int[]){ [2 ... 5] = 1 }), Z13 = sizeof((struct S[]){ { 1 }, [3] = { 2 } }),
          W1 = sizeof((int[]){ L"ab" }), W2 = sizeof((unsigned short[]){ u"abc" }), W3 = sizeof((char[]){ u8"ab" })
        };
        __typeof__((int[]){ 3, 4, 5 }) gv;
        int w[] = { L"ab" };
        """)
    assert values(g) == {"Z1": 4, "Z4": 40, "Z6": 8, "Z7": 6, "Z8": 16, "Z9": 24, "Z10": 32, "Z12": 24, "Z13": 64,
                         "W1": 12, "W2": 8, "W3": 3}
    assert g.nodes[var(g, "w")]["array_lengths"] == [3]


def test_compound_literal_in_typeof_is_an_integer_constant(tmp_path):
    for gnu in (True, False):
        assert first_error(tmp_path, "_Static_assert(sizeof((int[]){1,2,3,4}) == 16, \"\");\n"
                                     "enum { Z = sizeof(__typeof__((int[]){1,2})) };\n", gnu) is None


# -- R3: builtins ------------------------------------------------------------------------------------------------
def test_bit_builtins(tmp_path):
    g = graph_of(tmp_path, """\
        enum {
          A1 = __builtin_popcount(0xff), A2 = __builtin_popcountl(-1L), A4 = __builtin_clz(1u), A6 = __builtin_clzll(3ull),
          A7 = __builtin_clzs(1), A10 = __builtin_ctzll(1ull << 40), A12 = __builtin_ffs(0), A14 = __builtin_ffsl(1L << 33),
          A16 = __builtin_parity(7), A19 = __builtin_clrsb(0), A21 = __builtin_clrsb(1), A23 = __builtin_clrsbll(-256LL),
          A24 = __builtin_bswap16(0x1234), A26 = (int)(__builtin_bswap64(0x1122334455667788ULL) >> 32),
          A27 = __builtin_bitreverse8(1), A31 = __builtin_rotateleft8(0x81, 1), A33 = (int)__builtin_rotateleft32(1, 33),
          A35 = __builtin_rotateright8(1, 1), A40 = __builtin_clz(-1)
        };
        """)
    assert values(g) == {"A1": 8, "A2": 64, "A4": 31, "A6": 62, "A7": 15, "A10": 40, "A12": 0, "A14": 34, "A16": 1,
                         "A19": 31, "A21": 30, "A23": 55, "A24": 13330, "A26": -2005440939, "A27": 128, "A31": 3,
                         "A33": 2, "A35": 128, "A40": 0}


def test_classify_strings_constant_p_and_others(tmp_path):
    g = graph_of(tmp_path, """\
        struct S { int a; }; union U { int a; }; enum E { E0 };
        void fn(void);
        int arr[3], x;
        const int k = 3;
        static const char msg[] = "hello";
        struct S gs; union U gu;
        enum {
          C1 = __builtin_classify_type(0), C2 = __builtin_classify_type((void *)0), C3 = __builtin_classify_type(1.0f),
          C5 = __builtin_classify_type('a'), C7 = __builtin_classify_type((_Bool)1), C8 = __builtin_classify_type(E0),
          C9 = __builtin_classify_type(arr), C10 = __builtin_classify_type(fn), C17 = __builtin_classify_type(gs),
          C18 = __builtin_classify_type(gu), C19 = __builtin_classify_type((_Complex double)1),
          S1 = __builtin_strlen("hello"), S2 = __builtin_strlen("ab\\0cd"), S4 = __builtin_strlen("hello" + 2),
          S5 = __builtin_strcmp("abc", "abd"), S8 = __builtin_strncmp("abcx", "abcy", 3), S9 = __builtin_memcmp("ab", "ac", 2),
          S11 = __builtin_wcslen(L"wide"), S15 = __builtin_strcmp("\\xff", "a"), T1 = __builtin_strlen(msg),
          T2 = __builtin_strcmp(msg, "help"), T3 = __builtin_strchr(msg, 'l') - msg,
          P1 = __builtin_constant_p(1), P2 = __builtin_constant_p(k), P3 = __builtin_constant_p(x),
          P4 = __builtin_constant_p("abc"), P6 = __builtin_constant_p(&x), P8 = __builtin_constant_p(x++),
          P10 = __builtin_constant_p("abc" + 1),
          M1 = __builtin_eh_return_data_regno(1), M3 = __atomic_always_lock_free(4, 0), M4 = __atomic_always_lock_free(16, 0),
          M8 = __builtin_is_aligned(16, 8), M9 = __builtin_align_up(13, 8), X1 = __builtin_expect(5, 1),
          H1 = __builtin_choose_expr(1, 5, x), H2 = __builtin_choose_expr(0, 5, 6),
          O1 = __builtin_object_size(arr, 0), O2 = __builtin_object_size(&arr[1], 1), O3 = __builtin_object_size(&gs, 3)
        };
        """)
    assert values(g) == {"E0": 0, "C1": 1, "C2": 5, "C3": 8, "C5": 1, "C7": 4, "C8": 1, "C9": 5, "C10": 5, "C17": 12,
                         "C18": 13, "C19": 9, "S1": 5, "S2": 2, "S4": 3, "S5": -1, "S8": 0, "S9": -1, "S11": 4,
                         "S15": 1, "T1": 5, "T2": -1, "T3": 2, "P1": 1, "P2": 1, "P3": 0, "P4": 1, "P6": 0, "P8": 0,
                         "P10": 0, "M1": 1, "M3": 1, "M4": 0, "M8": 1, "M9": 16, "X1": 5, "H1": 5, "H2": 6,
                         "O1": 12, "O2": 8, "O3": 4}


def test_floating_builtins(tmp_path):
    g = graph_of(tmp_path, """\
        enum {
          F1 = __builtin_isinf(__builtin_inf()), F2 = __builtin_isnan(__builtin_nan("")), F5 = __builtin_isnormal(1e-310),
          F6 = __builtin_issubnormal(1e-310), F7 = __builtin_iszero(-0.0), F8 = __builtin_isinf_sign(-__builtin_inf()),
          F9 = __builtin_issignaling(__builtin_nans("")), F10 = __builtin_fpclassify(10, 11, 12, 13, 14, 0.0),
          F12 = __builtin_isfpclass(1.0, 0x100), F14 = (int)__builtin_copysign(2.0, -1.0), F15 = (int)__builtin_fmax(1.0, 7.0),
          F18 = __builtin_isnormal(1e-40f), F21 = (int)__builtin_fmax(__builtin_nan(""), 3.0), F23 = __builtin_isfpclass(-0.0, 0x20)
        };
        """)
    assert values(g) == {"F1": 1, "F2": 1, "F5": 0, "F6": 1, "F7": 1, "F8": -1, "F9": 1, "F10": 14, "F12": 1,
                         "F14": -2, "F15": 7, "F18": 0, "F21": 3, "F23": 1}


def test_complex_and_os_log_builtins(tmp_path):
    g = graph_of(tmp_path, """\
        enum { C1 = (int)__real__ __builtin_complex(3.0, 4.0), C2 = (int)__imag__ __builtin_complex(3.0, 4.0),
               C3 = (int)(__builtin_complex(1.0, 2.0) * __builtin_complex(3.0, 4.0)), C4 = __imag__ 7,
               L0 = __builtin_os_log_format_buffer_size(""), L1 = __builtin_os_log_format_buffer_size("%d %ld", 1, 2L),
               L2 = __builtin_os_log_format_buffer_size("%*d %.*s", 3, 4, 5, "ab"),
               L3 = __builtin_os_log_format_buffer_size("%.4s %m", "abcd"),
               L4 = __builtin_os_log_format_buffer_size("%{public, mask.abc}d", 1) };
        """)
    assert values(g) == {"C1": 3, "C2": 4, "C3": -5, "C4": 0, "L0": 2, "L1": 18, "L2": 30, "L3": 20, "L4": 18}


@pytest.mark.parametrize("text, place", [
    ("enum { B9 = __builtin_abs(-3) };\n", "1:13"),             # not constant-evaluated by Clang 18
    ("enum { B9 = 1 + __builtin_labs(-3) };\n", "1:17"),
    ("enum { Z = __builtin_clz(0) };\n", "1:12"),               # undefined for 0
    ("enum { G1 = __builtin_isnan(__builtin_nan(\"abc\")) };\n", "1:29"),
    ("enum { O8 = __builtin_object_size(\"abc\", 0) };\n", "1:13"),
    ("char buf[4];\nenum { L1 = __builtin_strlen(buf) };\n", "2:30"),    # the read of the argument
    ("int r;\nenum { V1 = __builtin_add_overflow(1, 2, &r) };\n", "2:13"),
    ("static unsigned long strlen(const char *s) { return 0; }\nenum { L1 = strlen(\"abc\") };\n", "2:13"),
])
def test_builtins_that_are_not_constants(tmp_path, text, place):
    for gnu in (True, False):
        found = first_error(tmp_path, text, gnu)
        assert found is not None and found.startswith(place + ": expression is not an integer constant"), found


def test_builtins_in_constant_contexts(tmp_path):
    text = """\
        int a[__builtin_choose_expr(1, 3, 1)];
        int b[__builtin_popcount(7)];
        int c[__builtin_classify_type(1) + 1];
        int d[sizeof(int) == 4 ? __builtin_strlen("abcd") : 1];
        struct S { unsigned f : __builtin_choose_expr(1, 3, 40); };
        _Static_assert(__builtin_popcount(3) == 2, "");
        unsigned long strlen(const char *);
        enum { L1 = strlen("abc") };
        """
    for gnu in (True, False):
        assert first_error(tmp_path, text, gnu) is None          # integer constant expressions (CheckEvalInICE)
    g = graph_of(tmp_path, text)
    assert [g.nodes[var(g, n)]["array_lengths"] for n in "abcd"] == [[3], [3], [2], [4]]
    assert first_error(tmp_path, "_Static_assert(__builtin_popcount(3) == 5, \"\");\n").startswith(
        "1:16: static assertion failed")
    assert first_error(tmp_path, "int a[__builtin_choose_expr(1, -1, 1)];\n").startswith(
        "1:7: 'a' declared as an array with a negative size")
    assert first_error(tmp_path, """\
        int sw(int x) {
          switch (x) {
          case __builtin_choose_expr(0, 1, 2): return 1;
          case __builtin_popcount(0xf): return 2;
          case __builtin_choose_expr(1, 2, 9): return 3;
          }
          return 0;
        }
        """).startswith("5:8: duplicate case value '2'")


def test_builtin_conditions_prune_the_cfg(tmp_path):
    g = graph_of(tmp_path, """        int s1(void); int s2(void); int s3(void); int s4(void); int s5(void);
        void t1(void) {
          if (__builtin_choose_expr(1, 0, 1)) s1();
          if (__builtin_popcount(0)) s2();
          if (__builtin_strlen("")) s3();
          if (__builtin_classify_type(1) == 1) s4(); else s5();
        }
        """)
    reached = calls_reached(g)
    assert "s4" in reached
    for name in ("s1", "s2", "s3", "s5"):
        assert name not in reached, name


# -- R5: vector_size and mode ---------------------------------------------------------------------------------------
def test_vector_and_mode_types_have_clang_sizes(tmp_path):
    g = graph_of(tmp_path, """\
        typedef int v4si __attribute__((vector_size(16)));
        typedef float v8sf __attribute__((vector_size(32)));
        typedef char v3c __attribute__((vector_size(3)));
        typedef int v6i __attribute__((vector_size(24)));
        typedef __attribute__((vector_size(8))) unsigned char v8uc;
        typedef int di_int __attribute__((mode(DI)));
        typedef unsigned qi_u __attribute__((mode(QI)));
        typedef int ti_i __attribute__((mode(TI)));
        typedef float xf_f __attribute__((mode(XF)));
        typedef int word_i __attribute__((mode(word)));
        typedef int v4 __attribute__((mode(V4SI)));
        struct S { char c; v4si v; };
        struct T { qi_u a; di_int b; qi_u c; };
        int gv __attribute__((vector_size(16)));
        v4si arr[3];
        enum {
          SV = sizeof(v4si), AV = _Alignof(v4si), S8 = sizeof(v8sf), A8 = _Alignof(v8sf), S3 = sizeof(v3c),
          A3 = _Alignof(v3c), S6 = sizeof(v6i), A6 = _Alignof(v6i), SU = sizeof(v8uc), SDI = sizeof(di_int),
          SQI = sizeof(qi_u), STI = sizeof(ti_i), SXF = sizeof(xf_f), SW = sizeof(word_i), SV4 = sizeof(v4),
          SS = sizeof(struct S), OV = __builtin_offsetof(struct S, v), ST = sizeof(struct T),
          OB = __builtin_offsetof(struct T, b), SG = sizeof gv, SA = sizeof arr, NEG = (di_int)-1 < 0,
          BIG = (di_int)1 << 40 != 0
        };
        """)
    assert values(g) == {"SV": 16, "AV": 16, "S8": 32, "A8": 32, "S3": 4, "A3": 4, "S6": 32, "A6": 32, "SU": 8,
                         "SDI": 8, "SQI": 1, "STI": 16, "SXF": 16, "SW": 8, "SV4": 16, "SS": 32, "OV": 16, "ST": 24,
                         "OB": 8, "SG": 16, "SA": 48, "NEG": 1, "BIG": 1}


@pytest.mark.parametrize("text, error", [
    ("typedef int q __attribute__((mode(ZZ)));\n", "1:30: unknown machine mode 'ZZ'"),
    ("typedef float q __attribute__((mode(DI)));\n", "1:32: type of machine mode does not match type of base type"),
    ("typedef int *q __attribute__((mode(DI)));\n",
     "1:31: mode attribute only supported for integer and floating-point types"),
    ("typedef int v __attribute__((vector_size(6)));\n",
     "1:30: vector size not an integral multiple of component size"),
    ("typedef int *pv __attribute__((vector_size(16)));\n", "1:32: invalid vector element type 'int *'"),
    ("typedef _Bool vb __attribute__((vector_size(16)));\n", "1:33: invalid vector element type '_Bool'"),
    ("typedef int vz __attribute__((vector_size(0)));\n", "1:31: zero vector size"),
    ("int n;\ntypedef int vn __attribute__((vector_size(n)));\n",
     "2:31: vector_size attribute requires an integer constant"),
])
def test_vector_and_mode_errors(tmp_path, text, error):
    for gnu in (True, False):
        found = first_error(tmp_path, text, gnu)
        assert found is not None and found.startswith(error), found


def test_vector_and_mode_on_arm(tmp_path, monkeypatch):
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-musleabi")
    monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    path = tmp_path / "arm.c"
    path.write_text("typedef int v4si __attribute__((vector_size(16)));\n"
                    "typedef int di_int __attribute__((mode(DI)));\n"
                    "typedef int word_i __attribute__((mode(word)));\n"
                    "enum { AV = _Alignof(v4si), SV = sizeof(v4si), SDI = sizeof(di_int), SW = sizeof(word_i) };\n",
                    encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert values(g) == {"AV": 8, "SV": 16, "SDI": 8, "SW": 4}       # (ARM: vectors aligned to 8 at most)
    assert first_error(tmp_path, "typedef float xf_f __attribute__((mode(XF)));\n").startswith(
        "1:35: unsupported machine mode 'XF'")


# -- R6: tentative definitions --------------------------------------------------------------------------------------
def test_tentative_array_definitions_get_one_element(tmp_path):
    g = graph_of(tmp_path, """\
        int t[];
        static int u[];
        int later[];
        int later[3];
        int twice[];
        int twice[];
        extern int e[];
        int get(void) { return t[0] + u[0] + e[0]; }
        """)
    assert g.nodes[var(g, "t")]["array_lengths"] == [1]
    assert g.nodes[var(g, "u")]["array_lengths"] == [1]
    assert g.nodes[var(g, "later")]["array_lengths"] == [3]
    assert [r["array_lengths"] for r in g.nodes[var(g, "twice")]["decls"]] == [[None], [1]]   # the acting definition
    assert g.nodes[var(g, "e")]["array_lengths"] == [None]                                  # extern: no definition
    assert [r["type"] for r in g.nodes[var(g, "t")]["decls"]] == ["int [1]"]



# -- floating-point folding (APFloat), complex values, pedantic parse errors after Sema errors -----------------------
_PRECISION = """\
    enum {
      P63 = (1.0L + 0x1p-63L) != 1.0L, P64 = (1.0L + 0x1p-64L) != 1.0L, P112 = (1.0L + 0x1p-112L) != 1.0L,
      TINY = 1e-4000L > 0, DEN2 = 0x1p-16446L > 0, Q = 0x1p-16494L > 0, THIRD = (long long)((1.0L / 3) * 0x1p62L),
      F1 = 0.1f + 0.2f == 0.3f, F3 = (long long)((0.1f * 3) * 0x1p40), D1 = 0.1 + 0.2 == 0.3, L1 = 0.1L + 0.2L == 0.3L,
      C1 = __builtin_isinf(1e4000L), C2 = __builtin_issubnormal(0x1p-16382L / 2)
    };
    """


@pytest.mark.parametrize("target, expected", [
    (None, {"P63": 1, "P64": 0, "P112": 0, "TINY": 1, "DEN2": 0, "Q": 0, "THIRD": 1537228672809129301, "F1": 1,
            "F3": 329853501440, "D1": 0, "L1": 1, "C1": 0, "C2": 1}),                  # x86-64: x87 80-bit
    ("aarch64", {"P63": 1, "P64": 1, "P112": 1, "TINY": 1, "DEN2": 1, "Q": 1, "THIRD": 1537228672809129301,
                 "F1": 1, "F3": 329853501440, "D1": 0, "L1": 0, "C1": 0, "C2": 1}),    # IEEE quad
    ("arm", {"P63": 0, "P64": 0, "P112": 0, "TINY": 0, "DEN2": 0, "Q": 0, "THIRD": 1537228672809129216, "F1": 1,
             "F3": 329853501440, "D1": 0, "L1": 0, "C1": 1, "C2": 0}),                 # long double = double
])
def test_long_double_and_float_folding_per_target(tmp_path, monkeypatch, target, expected):
    if target is not None:
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    if target == "arm":
        monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    path = tmp_path / "fp.c"
    path.write_text(textwrap.dedent(_PRECISION), encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert values(g) == expected


def test_float_literals_round_once(tmp_path):
    g = graph_of(tmp_path, """\
        enum {
          A = (long long)(0x1.fffffep127f / 0x1p100), B = __builtin_isinf(3.5e38f), C = __builtin_issubnormal(1e-40f),
          D = 1e-46f == 0, E = (long long)(1.000000059604644775390625f * 0x1p40), G = 0x1.0000011p0f == 0x1.000002p0f,
          H = 0x1.0000010p0f == 1.0f, HX1 = 0x1.00000000000008p0 == 1.0, HX2 = 0x1.00000000000018p0 == 0x1.0000000000002p0
        };
        """)
    assert values(g) == {"A": 268435440, "B": 1, "C": 1, "D": 1, "E": 1099511627776, "G": 1, "H": 1, "HX1": 1,
                         "HX2": 1}


def test_complex_arithmetic_as_annex_g(tmp_path):
    g = graph_of(tmp_path, """\
        enum {
          D1 = (int)__real__ (__builtin_complex(1.0, 2.0) / __builtin_complex(3.0, 4.0) * 1000),
          D2 = (int)(__imag__ (__builtin_complex(1.0, 2.0) / __builtin_complex(3.0, 4.0)) * 1000),
          D3 = __builtin_isinf(__real__ (__builtin_complex(1.0, 2.0) / __builtin_complex(0.0, 0.0))),
          D4 = __builtin_isnan(__real__ (__builtin_complex(__builtin_inf(), 2.0) / __builtin_complex(__builtin_inf(), 0.0))),
          D5 = (int)(__real__ (__builtin_complex(1e300, 1e300) / __builtin_complex(1e300, 1e-300)) * 1000),
          D7 = (int)(__imag__ (2.0 / __builtin_complex(0.0, 1.0)) * 10),
          D11 = (long long)(__real__ (__builtin_complex(1.0L, 2.0L) / __builtin_complex(3.0L, 4.0L)) * 0x1p62L),
          M1 = __builtin_isinf(__real__ (__builtin_complex(__builtin_inf(), __builtin_nan("")) * __builtin_complex(1.0, 1.0))),
          I1 = __real__ ((_Complex int)7 / (_Complex int)2), J2 = (int)__real__ (2.0i * 2.0i), J3 = (int)__imag__ ~(1.0 + 2.0i)
        };
        """)
    assert values(g) == {"D1": 440, "D2": 80, "D3": 1, "D4": 1, "D5": 1000, "D7": -20, "D11": 2029141848108050677,
                         "M1": 1, "I1": 3, "J2": -4, "J3": -2}


def test_nan_and_zero_signs(tmp_path):
    g = graph_of(tmp_path, """\
        enum {
          S1 = (int)__builtin_copysign(1.0, -__builtin_nan("") + 1.0), S2 = (int)__builtin_copysign(1.0, 0.0 / 0.0),
          S5 = (int)__builtin_copysign(1.0, 1.0 - -__builtin_nan("")), S8 = (int)__builtin_copysign(1.0, -0.0 - 0.0),
          S7 = (int)__builtin_copysign(1.0, -0.0 + 0.0), S15 = (int)__builtin_copysign(1.0, __builtin_fmin(0.0, -0.0))
        };
        """)
    assert values(g) == {"S1": -1, "S2": 1, "S5": -1, "S8": -1, "S7": 1, "S15": -1}


def test_undefined_behavior_makes_a_builtin_call_no_ice(tmp_path):
    # (CheckEvalInICE evaluates as a constant expression: a signed overflow stops it, the fold goes on)
    text = "enum { A = __builtin_iszero((double)(1000000007 * 16777217)) };\n"
    assert first_error(tmp_path, text) is None
    assert first_error(tmp_path, text, gnu=False).startswith("1:12: expression is not an integer constant expression;")


@pytest.mark.parametrize("text, place", [
    ('enum { A = sizeof((char[]){ { "x" } }), B = sizeof((int[]){ }) };\n', "1:31"),
    ('enum { A = sizeof((char[]){ { "x" } }), B = 0b101 };\n', "1:31"),
    ('enum { A = sizeof((char[]){ { "x" } }), B$ = 1 };\n', "1:31"),
    ('int y[4] = { [0] = sizeof((char[]){ { "x" } }), [1 ... 2] = 1 };\n', "1:39"),
    ('enum { B = 0b1, A = sizeof((char[]){ { "x" } }) };\n', "1:12"),       # the extension first: it comes first
])
def test_pedantic_parse_errors_after_earlier_constraint_errors(tmp_path, text, place):
    found = first_error(tmp_path, text, gnu=False)
    assert found is not None and found.startswith(place), found


def test_classification_builtins_need_a_floating_argument(tmp_path):
    assert first_error(tmp_path, "enum { A = __builtin_isinf((3)) };\n").startswith(
        "1:28: floating point classification requires argument of floating point type (passed in 'int')")


def test_negative_size_in_a_prototype(tmp_path):
    assert first_error(tmp_path, "void g(int (*p)[-1]);\n").startswith(
        "1:17: 'p' declared as an array with a negative size")



# -- expressions in declarators: prototypes, function pointer parameters, return types, typedefs, K&R -------------
@pytest.mark.parametrize("text, gnu, strict", [
    ("void f(int a[sizeof(void)]);\n", None,
     "1:14: GNU extension (invalid application of 'sizeof' to a void type)"),
    ('void f(int a[sizeof((char[]){ { "x" } })]);\n', "1:33: ", "1:33: "),
    ("void f(int a[sizeof(struct S { int x; })]);\nstruct S s;\n",
     "2:10: tentative definition has type 'struct S' that is never completed", None),
    ("struct S { int y; };\nvoid f(int a[sizeof(struct S { int x; })]);\nstruct S s2;\n", None, None),
    ("void f(int a[1 ? (void)0 : 1]);\n", "1:14: size of array has non-integer type 'void'",
     "1:18: C99 forbids conditional expressions with only one void side"),
    ("void f(void (*cb)(int a[-1]));\n", "1:25: 'a' declared as an array with a negative size", None),
    ("int (*h(void))[(1, 2)];\n", "1:7: function declaration cannot have variably modified type", None),
    ("int gz = _Generic(0, int (*)[(1, 2)]: 1, default: 2);\n",
     "1:22: in generic association is a variably modified type", None),
    ("void g(void) { typedef int T[(1, 2)]; static T x; }\n",
     "1:48: variable length array declaration cannot have 'static' storage duration", None),
    ("int f(a, n) int a[n]; int n; { return 0; }\n", "1:19: use of undeclared identifier 'n'", None),
    ("foo(int[-1]);\n", "1:9: array size is negative", None),
    ("void g(void) { void h(int a[sizeof(struct Z { int q; })]); struct Z z; }\n",
     "1:69: variable has incomplete type 'struct Z'", None),
])
def test_expressions_in_declarators_are_checked(tmp_path, text, gnu, strict):
    found = first_error(tmp_path, text)
    if gnu is None:
        assert found is None, found
    else:
        assert found is not None and found.startswith(gnu.split(" ")[0]) and gnu.split(": ", 1)[-1] in found, found
    expected = strict if strict is not None else gnu
    found = first_error(tmp_path, text, gnu=False)
    if expected is None:
        assert found is None, found
    else:
        assert found is not None and found.startswith(expected.split(" ")[0]), found


def test_prototype_bounds_are_nodes(tmp_path):
    g = graph_of(tmp_path, """\
        enum { N = 4 };
        void p(char buf[16], void (*cb)(int n, int a[n + N]));
        int (*r(void))[N];
        int f(void) { void h(int a[N]); return 0; }
        """)
    params = {d["name"]: n for n, d in g.nodes(data=True) if d.get("prototype")}
    assert {"buf", "cb", "n", "a"} <= set(params)
    sizes = [(e["derivation"], g.nodes[v].get("raw") or g.nodes[v].get("name")) for _, v, e in
             g.out_edges(params["buf"], data=True) if e.get("role") == "size"]
    assert sizes == [("[]", "16")]
    nested = sorted(e["derivation"] for _, v, e in g.out_edges(params["cb"], data=True) if e.get("role") == "size")
    assert nested == ["*(1)[]"]
    r = one(g, M.FUNC, name="r")
    assert [e["derivation"] for _, _, e in g.out_edges(r, data=True) if e.get("role") == "size"] == ["*[]"]
    f = one(g, M.FUNC, name="f")
    decl = [e for _, _, e in g.edges(data=True) if e.get("layer") == M.AST and e.get("decl_children")]
    assert decl and all(g.nodes[c]["kind"] for c in decl[0]["decl_children"])


def test_minimum_divided_by_minus_one_after_promotion(tmp_path):
    # CheckICE looks at the converted operands: `(signed char)0x80 / -1` divides the int -128, an ICE; only the
    # minimum of the division's own type is not (audit-7 ce01 E18, which made E19 the first error in strict mode)
    text = "enum { A = (signed char)0x80 / -1, B = (short)-32768 / -1, E19 = (__typeof__(1ull))-1 == ~0ULL };\n"
    assert first_error(tmp_path, text, gnu=False) is None
    assert values(graph_of(tmp_path, text)) == {"A": 128, "B": 32768, "E19": 1}
    assert first_error(tmp_path, "enum { D = (-2147483647 - 1) / -1 };\n", gnu=False).startswith(
        "1:12: expression is not an integer constant expression;")
