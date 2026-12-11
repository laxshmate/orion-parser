"""Regressions for the eighth independent audit of the C analysis, literals, constant values and the target ABI
(2026-12-11, docs/specs/c-property-graph-spec.md §12.21.1): hexadecimal floating constants beyond double, the GNU
`q` suffix (__float128), the types of integer, character and string literals on x86-64 / 32-bit ARM / AArch64,
enumerations with the underlying type _Bool, `_Generic` with __float128, the order of Sema's errors and the integer
constant expression check, `__real__` / `__imag__` of integers, arrays of variable length arrays, the built-in
AArch64 target, __atomic_always_lock_free per target and the types a target does not have.  Values and places are
clang 18.1.8's (`-std=c17 -fgnu-keywords` / `-std=c17 -pedantic-errors`, --target=x86_64-linux-gnu,
arm-linux-musleabi, aarch64-linux-gnu), checked by hand; tests/conformance/c_cases/a8_* and c_pedantic/a8_* compare
files with clang mechanically."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_audit5 import calls_reached
from test_c_builder import graph_of, var

SRC = str(Path(__file__).resolve().parents[2] / "src")
TARGETS = {"x86": None, "arm": ("arm-linux-musleabi", "builtin:arm"),
           "aarch64": ("aarch64-linux-gnu", "builtin:aarch64")}


def values(g):
    return {d["name"]: d.get("value") for _, d in g.nodes(data=True) if d.get("role") == "enumerator"}


def on_target(monkeypatch, target):
    if TARGETS[target] is not None:
        monkeypatch.setenv("ORION_CLANG_TARGET", TARGETS[target][0])
        monkeypatch.setenv("ORION_C_TARGET", TARGETS[target][1])


def build(tmp_path, text, gnu=True, name="t.c"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
    return build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=gnu), root=tmp_path)


def first_error(tmp_path, text, gnu=True):
    """Orion's first error as ``line:col: message`` (None if it accepts)."""
    try:
        build(tmp_path, text, gnu, "g.c" if gnu else "s.c")
    except Exception as error:      # noqa: BLE001 - the message is checked
        return str(error).splitlines()[0].split(".c:", 1)[-1]
    return None


# -- R1: a hexadecimal floating constant beyond double's range ------------------------------------------------------
def test_hex_float_beyond_double_is_infinity_not_a_crash(tmp_path):
    text = """\
        long double big_ld(void) { return 0x1.fffffffffffffffep16383L; }
        double inf_d(void) { return 0x1p1024; }
        __float128 big_q(void) { return 0x1p16000Q; }
        enum { H1 = 0x1p1100L > 0x1p1000L, H2 = (int)(0x1p1030L / 0x1p1025L), H3 = __builtin_isinf(0x1p1024) };
        """
    g = build(tmp_path, text)
    assert values(g) == {"H1": 1, "H2": 32, "H3": 1}
    assert first_error(tmp_path, text, gnu=False) == \
        "4:13: expression is not an integer constant expression; folding it to a constant is a GNU extension"


# -- R2: the GNU q / Q suffix: __float128, IEEE binary128 ------------------------------------------------------------
_Q = """\
    enum {
      Q1 = 1.0Q > 0.5Q, Q2 = (int)(2.5q * 2), Q3 = (1.0q + 0x1p-112q) > 1.0q, Q4 = sizeof(1.0q),
      Q5 = __builtin_classify_type(1.0Q), Q6 = (1.0Q + 0x1p-113Q) > 1.0Q, Q7 = _Alignof(1.0q),
      Q8 = (long long)((__float128)1 / 7 * 0x1p62Q) & 0xffffff,
      Q9 = _Generic(1.0q, long double: 1, __float128: 2, default: 3),
    };
    """


@pytest.mark.parametrize("target", ["x86", "arm", "aarch64"])
def test_q_suffix_is_float128_on_every_target(tmp_path, monkeypatch, target):
    on_target(monkeypatch, target)
    text = _Q if target == "x86" else _Q.replace("__float128: 2, ", "").replace("(__float128)1", "1.0q")
    g = build(tmp_path, text)
    expected = {"Q1": 1, "Q2": 5, "Q3": 1, "Q4": 16, "Q5": 8, "Q6": 0, "Q7": 16, "Q8": 9586980, "Q9": 2}
    if target != "x86":
        expected["Q9"] = 3          # (the type name __float128 is not supported there: no association)
    assert values(g) == expected
    assert first_error(tmp_path, text, gnu=False) == \
        "2:8: expression is not an integer constant expression; folding it to a constant is a GNU extension"


def test_q_condition_is_pruned_from_the_cfg(tmp_path):
    g = graph_of(tmp_path, """\
        int s7(void); int s8(void); int s9(void);
        void t1(void) {
          if ((long double)1e-4940L) s7();
          if (1.0Q < 0) s8();
          s9();
        }
        """)
    assert calls_reached(g) == {"s7", "s9"}


# -- R3: integer literal types (C17 6.4.4.1) on each target ----------------------------------------------------------
_INT = """\
    #define T(x) _Generic((x), int: 1, unsigned: 2, long: 3, unsigned long: 4, long long: 5, unsigned long long: 6, \\
                          default: 9)
    enum {
      L1 = T(2147483647), L2 = T(2147483648), L3 = T(0x7fffffff), L4 = T(0x80000000), L5 = T(4294967295),
      L6 = T(0xffffffff), L7 = T(0x100000000), L8 = T(9223372036854775807), L9 = T(0x8000000000000000),
      L10 = T(1u), L11 = T(1ul), L12 = T(1ull), L13 = T(1LL), L14 = T(017777777777), L15 = T(020000000000),
      L16 = T(1lu), L17 = T(1Ull), L18 = T(4294967296u), L19 = sizeof(1LL), L20 = sizeof(2147483648),
      L21 = sizeof(0x8000000000000000), L22 = T(-2147483648), L23 = T(1ll + 1ll), L24 = T(sizeof(int)),
      L25 = T((char *)0 - (char *)0), L26 = T(__builtin_offsetof(struct { int a; }, a)),
    };
    """
_INT_EXPECTED = {
    "x86": [1, 3, 1, 2, 3, 2, 3, 3, 4, 2, 4, 6, 5, 1, 2, 4, 6, 4, 8, 8, 8, 3, 5, 4, 3, 4],
    "aarch64": [1, 3, 1, 2, 3, 2, 3, 3, 4, 2, 4, 6, 5, 1, 2, 4, 6, 4, 8, 8, 8, 3, 5, 4, 3, 4],
    "arm": [1, 5, 1, 2, 5, 2, 5, 5, 6, 2, 4, 6, 5, 1, 2, 4, 6, 6, 8, 8, 8, 5, 5, 2, 1, 2],
}


@pytest.mark.parametrize("target", ["x86", "arm", "aarch64"])
def test_integer_literal_types_per_target(tmp_path, monkeypatch, target):
    on_target(monkeypatch, target)
    g = build(tmp_path, _INT)
    assert [values(g)[f"L{i}"] for i in range(1, 27)] == _INT_EXPECTED[target]


def test_long_long_literal_selects_long_long_in_the_cfg(tmp_path):
    g = graph_of(tmp_path, """\
        int s4(void); int s5(void); int s6(void);
        void t2(void) {
          if (__builtin_types_compatible_p(long, long long)) s4();
          if (_Generic(1LL, long: 1, default: 0)) s5(); else s6();
        }
        """)
    assert calls_reached(g) == {"s6"}


# -- R4: string literals: the prefix of the concatenation, UTF-8 / UTF-16 / UTF-32 code units -------------------------
@pytest.mark.parametrize("target", ["x86", "arm"])
def test_string_literal_types_and_lengths(tmp_path, monkeypatch, target):
    on_target(monkeypatch, target)
    g = build(tmp_path, """\
        #define T(x) _Generic((x), char *: 1, int *: 3, unsigned short *: 4, unsigned int *: 5, default: 9)
        enum {
          S1 = sizeof("a" U"bc"), S2 = sizeof(u"\\U0001F600"), S3 = sizeof("\\U0001F600"), S4 = sizeof(u8"é"),
          S5 = sizeof(u"a" "bc"), S6 = sizeof(L"" "x"), S7 = sizeof("é" "\\u00e9"), S8 = sizeof(U"\\U0001F600"),
          S9 = T(L"x"), S10 = T("a" u"b"), S11 = sizeof(L"\\xff\\x100"), S12 = (int)sizeof("\\377"),
          S13 = sizeof(u"\\xffff\\U00010000"), S14 = T(u8"a" "b"),
        };
        """)
    wide = 3 if target == "x86" else 5
    assert values(g) == {"S1": 16, "S2": 6, "S3": 5, "S4": 3, "S5": 8, "S6": 8, "S7": 5, "S8": 8, "S9": wide,
                         "S10": 4, "S11": 12, "S12": 2, "S13": 8, "S14": 1}


def test_array_operand_is_named_by_its_own_type(tmp_path):
    for text, message in [
        ("int a[4];\nvoid f(void) { int x = a; }\n",
         "2:20: incompatible pointer to integer conversion initializing 'int' with an expression of type 'int[4]'"),
        ('void f(void) { int y = "ab"; }\n',
         "1:20: incompatible pointer to integer conversion initializing 'int' with an expression of type 'char[3]'"),
        ("void g(void);\nvoid f(void) { int w = g; }\n",
         "2:20: incompatible pointer to integer conversion initializing 'int' with an expression of type "
         "'void (void)'"),
        ("int a[4];\nvoid h(int);\nvoid f(void) { h(a); }\n",
         "3:18: incompatible pointer to integer conversion passing 'int[4]' to parameter of type 'int'"),
    ]:
        assert first_error(tmp_path, text) == message


# -- R5: an enumeration with the fixed underlying type _Bool ---------------------------------------------------------
def test_conversion_to_a_bool_enumeration_keeps_one_bit(tmp_path):
    g = graph_of(tmp_path, """\
        enum B : _Bool { BF, BT };
        enum { V1 = (enum B)5, V2 = (enum B)0, V3 = (enum B)0.5, V4 = BT, V5 = (enum B)-1 + 0, V6 = (enum B)2,
               V7 = (enum B)2.0, V8 = (enum B)256, V9 = (_Bool)2 };
        """)
    # (one unsigned bit, not a conversion to bool: Clang's IntegralCast / FloatingToIntegral, saturated)
    assert {k: v for k, v in values(g).items() if k.startswith("V")} == {"V1": 1, "V2": 0, "V3": 0, "V4": 1,
                                                                        "V5": 1, "V6": 0, "V7": 1, "V8": 0, "V9": 1}
    assert values(g)["BT"] == 1         # (libclang's enum_value says -1: it sign-extends a _Bool; clang folds 1)


# -- R6: __float128 in _Generic and mode(TF) -------------------------------------------------------------------------
def test_generic_selects_float128(tmp_path):
    g = build(tmp_path, """\
        typedef float tf_t __attribute__((mode(TF)));
        __float128 q; long double ld; double d;
        #define T(x) _Generic((x), double: 4, long double: 6, __float128: 7, default: 9)
        enum { W1 = T((tf_t)0), W2 = T((__float128)0), W3 = T(q + d), W4 = T(q + ld), W5 = T(-q),
               W6 = T(q ? q : d), W7 = sizeof(tf_t), W8 = T(ld) };
        """)
    assert values(g) == {"W1": 7, "W2": 7, "W3": 7, "W4": 7, "W5": 7, "W6": 7, "W7": 16, "W8": 6}


# -- R8: the errors Sema makes while building an expression come before the constant expression check -------------
@pytest.mark.parametrize("text, place", [
    ("enum { F = __builtin_fabs(--0.0) < 1 };", "1:27"),
    ("enum { F = --0 };", "1:12"),
    ("int f(int); enum { F = f(--0) };", "1:26"),
    ("enum { F = (1, --0) };", "1:16"),
    ("void f(int x){ switch(x){ case __builtin_abs(--0): ; } }", "1:46"),
    ("struct S { int a : __builtin_abs(--0); };", "1:34"),
    ("struct S { int : __builtin_abs(--0); };", "1:32"),
])
def test_not_assignable_before_not_constant(tmp_path, text, place):
    for gnu in (True, False):
        assert first_error(tmp_path, text + "\n", gnu) == place + ": expression is not assignable"


def test_not_assignable_before_not_constant_in_order(tmp_path):
    # (a case range: GNU only; a later syntax error: the errors before it in Clang's order)
    assert first_error(tmp_path, "void f(int x){ switch(x){ case 1 ... __builtin_abs(--0): ; } }\n") == \
        "1:52: expression is not assignable"
    for text, place in [("enum { F = 1 + __builtin_fabs(--0.0) };\nint g(void) { return undeclared_q; }\n", "1:31"),
                        ("struct S { int a : __builtin_abs(--0); };\nint g(void) { return undeclared_q; }\n", "1:34"),
                        ("void f(int x){ switch(x){ case __builtin_abs(--0): ; } }\nint g(void) { return u_q; }\n",
                         "1:46")]:
        assert first_error(tmp_path, text) == place + ": expression is not assignable"


# -- R9: __real__ / __imag__ keep the operand's type --------------------------------------------------------------------
def test_real_imag_of_an_integer_is_that_integer(tmp_path):
    assert first_error(tmp_path, "enum { X = __builtin_isnan(__imag__ (7)) };\n") == \
        "1:28: floating point classification requires argument of floating point type (passed in 'int')"
    assert first_error(tmp_path, "char c;\nint a = __builtin_isnan(__real__ c);\n") == \
        "2:25: floating point classification requires argument of floating point type (passed in 'char')"
    g = build(tmp_path, """\
        char c; short s; _Complex int ci; float f; _Complex float cf;
        #define T(x) _Generic((x), char: 1, short: 2, int: 3, float: 4, default: 9)
        enum { A = T(__real__ c), B = T(__imag__ s), C = T(__imag__ ci), D = T(__imag__ f), E = T(__real__ cf) };
        """)
    assert values(g) == {"A": 1, "B": 2, "C": 3, "D": 4, "E": 4}


# -- R19: an array of a variable length array is one too (Clang's VariableArrayType) ---------------------------------
def test_array_of_vla_is_variable(tmp_path):
    g = graph_of(tmp_path, """\
        int f(int n, int m) {
          int b[3][m];
          typedef char row[n + 1];
          row r3[3];
          int (*q[3])[m];
          int c[3][4][m];
          return sizeof b + sizeof r3 + sizeof q + sizeof c;
        }
        """)
    lengths = {name: g.nodes[var(g, name)]["array_lengths"] for name in ("b", "r3", "q", "c")}
    assert lengths == {"b": ["?", "?"], "r3": ["?"], "q": [3], "c": ["?", "?", "?"]}


# -- R22: the type ABI of 32-bit ARM and AArch64 ---------------------------------------------------------------------
_ABI = """\
    #define T(x) _Generic((x), int: 1, unsigned: 2, long: 3, unsigned long: 4, default: 0)
    enum {
      A1 = sizeof(long), A2 = sizeof(void *), A3 = sizeof(long double), A4 = _Alignof(long double),
      A5 = sizeof(__builtin_va_list), A6 = _Alignof(__builtin_va_list), A7 = T(L'a'), A8 = (char)-1 < 0,
      A9 = T(sizeof(int)), A10 = T((char *)0 - (char *)0), A11 = L'\\xffffffff' > 0, A12 = _Alignof(long long),
      A16 = __atomic_always_lock_free(1, 0), A17 = __atomic_always_lock_free(2, 0),
      A18 = __atomic_always_lock_free(4, 0), A19 = __atomic_always_lock_free(8, 0),
      A20 = __atomic_always_lock_free(16, 0), A21 = __atomic_always_lock_free(32, 0),
      A22 = (int)(long long)(((((2.5f * 1e38f) * (char)-1) / 0x1p-149f) / 1e300) * 1e9) % 1000003,
    };
    """
_ABI_EXPECTED = {
    "x86": [8, 8, 16, 16, 24, 8, 1, 1, 4, 3, 0, 8, 1, 1, 1, 1, 0, 0, 0],
    "arm": [4, 4, 8, 8, 4, 4, 2, 0, 2, 1, 1, 8, 0, 0, 0, 0, 0, 0, -1],
    "aarch64": [8, 8, 16, 16, 32, 8, 2, 0, 4, 3, 1, 8, 1, 1, 1, 1, 1, 0, -1],
}


@pytest.mark.parametrize("target", ["x86", "arm", "aarch64"])
def test_type_abi_per_target(tmp_path, monkeypatch, target):
    on_target(monkeypatch, target)
    if target == "x86":
        monkeypatch.setenv("ORION_C_TARGET", "builtin:x86_64")
    g = build(tmp_path, _ABI)
    names = [f"A{i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16, 17, 18, 19, 20, 21, 22)]
    assert [values(g)[n] for n in names] == _ABI_EXPECTED[target]


@pytest.mark.parametrize("target, size, constant", [
    ("x86", 8, True), ("x86", 16, False), ("arm", 1, False), ("arm", 4, False), ("aarch64", 16, True),
])
def test_atomic_is_lock_free_constant_per_target(tmp_path, monkeypatch, target, size, constant):
    on_target(monkeypatch, target)
    if target == "x86":
        monkeypatch.setenv("ORION_C_TARGET", "builtin:x86_64")
    found = first_error(tmp_path, f"enum {{ A = __atomic_is_lock_free({size}, 0) }};\n")
    assert (found is None) == constant, found
    if not constant:
        assert found == "1:12: expression is not an integer constant expression"


@pytest.mark.parametrize("target, text, error", [
    ("arm", "__float128 a;\n", "1:1: __float128 is not supported on this target"),
    ("aarch64", "__float128 a;\n", "1:1: __float128 is not supported on this target"),
    ("arm", "unsigned __int128 b;\n", "1:10: __int128 is not supported on this target"),
    ("arm", "int c = sizeof(__float128);\n", "1:16: __float128 is not supported on this target"),
    ("arm", "struct S { __float128 f; };\n", "1:12: __float128 is not supported on this target"),
    ("arm", "void g(void) { (void)(__float128)1; }\n", "1:23: __float128 is not supported on this target"),
    ("aarch64", "unsigned __int128 b;\nlong double c = 1.0q;\n", None),
    ("x86", "__float128 a; unsigned __int128 b;\n", None),
])
def test_types_a_target_does_not_have(tmp_path, monkeypatch, target, text, error):
    on_target(monkeypatch, target)
    for gnu in (True, False):
        assert first_error(tmp_path, text, gnu) == error


def test_int128_typedef_names_are_not_predeclared_on_arm(tmp_path):
    """Clang predeclares __int128_t / __uint128_t only where the target has __int128 (the token adapter reads
    ORION_CLANG_TARGET when it is imported: a fresh interpreter)."""
    path = tmp_path / "i.c"
    path.write_text("__int128_t x;\n", encoding="utf-8")
    script = ("import sys\nfrom pathlib import Path\nfrom orionparser.graph.c_builder import build_c_graph\n"
              "from orionparser.languages.c.source_map import analyze_c_unit\np = Path(sys.argv[1])\n"
              "try:\n    build_c_graph(analyze_c_unit(p, root=p.parent), root=p.parent)\n    print('ACCEPT')\n"
              "except Exception as e:\n    print(str(e).split('.c:', 1)[-1])\n")
    seen = {}
    for target in ("arm", "aarch64", "x86"):
        env = dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1")
        env.pop("ORION_CLANG_TARGET", None)
        env.pop("ORION_C_TARGET", None)
        if TARGETS[target] is not None:
            env["ORION_CLANG_TARGET"], env["ORION_C_TARGET"] = TARGETS[target]
        seen[target] = subprocess.run([sys.executable, "-c", script, str(path)], capture_output=True, text=True,
                                      env=env).stdout.strip()
    assert seen == {"arm": "1:1: unknown type name '__int128_t'", "aarch64": "ACCEPT", "x86": "ACCEPT"}
