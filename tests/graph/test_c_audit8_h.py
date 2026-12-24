"""Regressions for the eighth independent audit of the C analysis, Maker H's part (2026-12-11,
docs/specs/c-property-graph-spec.md §12.21.2): array elements whose size is not a multiple of their alignment, _Atomic
(brace initializers, the type in pointer compatibility, the atomic builtins, the layout), GNU vectors (initializers,
__builtin_convertvector / __builtin_shufflevector), cleanup and the other GNU attributes, array designators, the
order of errors before a later syntax error, typeof in prototypes, and the bit-field layout of ARM / AArch64.  Values
and places are clang 18.1.8's (`-std=c17 -fgnu-keywords` / `-pedantic-errors`; x86_64-linux-gnu unless a target is
named), checked here by hand; tests/conformance/c_pedantic/a8h_* compare the same files with clang mechanically."""
import textwrap

import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import graph_of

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


def both(tmp_path, text, expected):
    for gnu in (True, False):
        found = first_error(tmp_path, text, gnu)
        if expected is None:
            assert found is None, (gnu, found)
        else:
            assert found is not None and found.startswith(expected), (gnu, found)


# -- R7: the size of an array's element is a multiple of its alignment ----------------------------------------------
@pytest.mark.parametrize("text, error", [
    ("typedef char C8 __attribute__((aligned(8)));\nstruct G { C8 arr[3]; };\n",
     "2:18: size of array element of type 'C8' (aka 'char') (1 bytes) isn't a multiple of its alignment (8 bytes)"),
    ("typedef char C8 __attribute__((aligned(8)));\nC8 a[1.0];\n", "2:5: size of array element"),     # before the size
    ("typedef char C8 __attribute__((aligned(8)));\nC8 a[3][-1];\n", "2:8: size of array element"),   # innermost first
    ("typedef char C8 __attribute__((aligned(8)));\nint f(C8 p[3]);\n", "2:11: size of array element"),
    ("typedef char C8 __attribute__((aligned(8)));\nC8 c; __typeof__(c) y[2];\n", "2:22: size of array element"),
    ("typedef struct { char c[3]; } S3 __attribute__((aligned(4)));\ntypedef S3 T3; T3 x[2];\n",
     "2:20: size of array element"),
    ("typedef char C8 __attribute__((aligned(8)));\n_Atomic(C8) q[3];\n", None),     # (_Atomic: 1 byte, aligned 1)
    ("typedef char C8 __attribute__((aligned(8)));\ntypedef C8 C1 __attribute__((aligned(1)));\nC1 a[3];\n", None),
    ("int z = sizeof(struct X[-1]);\n", "1:24: array has incomplete element type 'struct X'"),
])
def test_array_element_alignment(tmp_path, text, error):
    both(tmp_path, text, error)


# -- R22 (a): bit-fields on ARM / AArch64 (AAPCS: an unnamed bit-field gives the record its alignment) --------------
_BITFIELDS = """\
    struct A { char a; int : 0; char b; };
    struct B { char a; short : 3; char b; };
    struct C { char a; long long : 0; char b; };
    struct D { char a; long long : 5; char b; };
    union E { char a; int : 3; };
    struct G { int : 0; };
    struct O { char a; int : 0 __attribute__((aligned(8))); char b; };
    struct P { char a; int : 4 __attribute__((aligned(8))); char b; };
    struct T { char a; unsigned : 31; char b; };
    struct V { char a; struct { int : 0; } s; char b; };
    #pragma pack(push, 1)
    struct K { char a; int : 0; char b; };
    #pragma pack(pop)
    #define SZ(T) sizeof(struct T) * 100 + _Alignof(struct T)
    enum { BA = SZ(A), BB = SZ(B), BC = SZ(C), BD = SZ(D), BE = sizeof(union E) * 100 + _Alignof(union E),
           BG = SZ(G), BO = SZ(O), BP = SZ(P), BT = SZ(T), BV = SZ(V), BK = SZ(K), OO = __builtin_offsetof(struct O, b) };
    """


@pytest.mark.parametrize("target, expected", [
    (None, {"BA": 501, "BB": 301, "BC": 901, "BD": 301, "BE": 101, "BG": 1, "BO": 901, "BP": 1001, "BT": 901,
            "BV": 201, "BK": 501, "OO": 8}),
    ("arm", {"BA": 804, "BB": 402, "BC": 1608, "BD": 808, "BE": 404, "BG": 4, "BO": 1608, "BP": 1608, "BT": 1204,
             "BV": 804, "BK": 804, "OO": 8}),
    ("aarch64", {"BA": 804, "BB": 402, "BC": 1608, "BD": 808, "BE": 404, "BG": 4, "BO": 1608, "BP": 1608, "BT": 1204,
                 "BV": 804, "BK": 804, "OO": 8}),
])
def test_unnamed_bitfields_per_target(tmp_path, monkeypatch, target, expected):
    if target is not None:
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    if target == "arm":
        monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    path = tmp_path / "bf.c"
    path.write_text(textwrap.dedent(_BITFIELDS), encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert values(g) == expected


# -- R10: _Atomic -------------------------------------------------------------------------------------------------
_ATOMIC_LAYOUT = """\
    struct S3 { char c[3]; };
    struct S12 { int a[3]; };
    struct H { char a; _Atomic struct S3 s; };
    struct E { };
    enum { A1 = sizeof(_Atomic struct S3) * 100 + _Alignof(_Atomic struct S3),
           A3 = sizeof(_Atomic struct S12) * 100 + _Alignof(_Atomic struct S12),
           A7 = sizeof(_Atomic long double) * 100 + _Alignof(_Atomic long double),
           A9 = sizeof(struct H) * 100 + _Alignof(struct H), A13 = sizeof(_Atomic struct E) * 100 + _Alignof(_Atomic struct E),
           EE = sizeof(struct E) * 100 + _Alignof(struct E) };
    """


@pytest.mark.parametrize("target, expected", [
    (None, {"A1": 404, "A3": 1616, "A7": 1616, "A9": 804, "A13": 101, "EE": 1}),
    ("arm", {"A1": 404, "A3": 1204, "A7": 808, "A9": 804, "A13": 101, "EE": 1}),
    ("aarch64", {"A1": 404, "A3": 1616, "A7": 1616, "A9": 804, "A13": 101, "EE": 1}),
])
def test_atomic_layout_per_target(tmp_path, monkeypatch, target, expected):
    if target is not None:
        monkeypatch.setenv("ORION_CLANG_TARGET", _TRIPLES[target])
    if target == "arm":
        monkeypatch.setenv("ORION_C_TARGET", "builtin:arm")
    path = tmp_path / "at.c"
    path.write_text(textwrap.dedent(_ATOMIC_LAYOUT), encoding="utf-8", newline="\n")
    g = build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
    assert values(g) == expected


@pytest.mark.parametrize("text, error", [
    ("_Atomic int x = { 1 };\n", "1:17: illegal initializer type '_Atomic(int)'"),
    ("struct Q { _Atomic int a; int b; } q = { { 1 }, 2 };\n", "1:42: illegal initializer type"),
    ("struct R { _Atomic struct P2 { int a; } p; } r = { 1 };\n", "1:52: initializing"),      # (no brace elision)
    ("_Atomic int x = { [0] = 1 };\n", "1:13: initialization of non-aggregate type"),
    ("struct S { int a; };\nvoid g(volatile void *);\nvoid h(_Atomic struct S *p) { g(p); }\n", None),
    ("_Atomic int a;\nint f(void) { return __atomic_load_n(&a, 0); }\n",
     "2:22: address argument to atomic operation must be a pointer to integer or pointer ('_Atomic(int) *' invalid)"),
    ("_Atomic int a;\nvoid f(void) { int t; __atomic_load(&a, &t, 0); }\n",
     "2:23: address argument to atomic operation must be a pointer to a trivially-copyable type"),
    ("int a;\nint f(void) { return __c11_atomic_load(&a, 0); }\n",
     "2:22: address argument to atomic operation must be a pointer to _Atomic type"),
    ("float a;\nint f(void) { return __sync_fetch_and_add(&a, 1); }\n",
     "2:22: address argument to atomic builtin must be a pointer to integer or pointer"),
    ("int a;\nint f(void) { return __sync_val_compare_and_swap(&a, 1); }\n",
     "2:55: too few arguments to function call, expected at least 3, have 2"),
    ("void g(void (*)(_Atomic int));\nvoid f(int);\nvoid h(void) { g(f); }\n", "3:18: incompatible function pointer"),
])
def test_atomics(tmp_path, text, error):
    both(tmp_path, text, error)


def test_atomic_pointer_compatibility_strict(tmp_path):
    assert first_error(tmp_path, "void g(int *);\nvoid h(_Atomic int *p) { g(p); }\n", gnu=False).startswith(
        "2:28: incompatible pointer types passing '_Atomic(int) *' to parameter of type 'int *'")
    assert first_error(tmp_path, "void h(_Atomic int *p, int *q) { (void)(p == q); }\n", gnu=False).startswith(
        "1:43: comparison of distinct pointer types")


def test_gcc_stdatomic_flag_init(tmp_path):
    # (GCC 11's <stdatomic.h>: ATOMIC_FLAG_INIT is `{ 0 }`, and the atomic_* macros call the GNU builtins on the
    # _Atomic object itself; the clang errors are at the use)
    found = first_error(tmp_path, "#include <stdatomic.h>\nstatic atomic_flag lock = ATOMIC_FLAG_INIT;\n")
    if found is not None and "stdatomic.h" in found:
        pytest.skip("no target profile with GCC's headers")
    assert found is not None and found.startswith("2:27: illegal initializer type"), found


# -- R11: vectors -------------------------------------------------------------------------------------------------
_VECTORS = """\
    typedef int v4si __attribute__((vector_size(16)));
    typedef float v4sf __attribute__((vector_size(16)));
    v4sf f(v4si c) { return __builtin_convertvector(c, v4sf); }
    v4si s(v4si a, v4si b) { return __builtin_shufflevector(a, b, 0, 5, 2, 7); }
    enum { VS = sizeof(v4si) / sizeof(((v4si){0})[0]), CS = sizeof(__builtin_convertvector((v4si){0}, v4sf)) };
    v4sf g = {1, 2};
    """


def test_vector_builtins_and_initializers(tmp_path):
    for gnu in (True, False):
        path = tmp_path / ("v.c" if gnu else "vs.c")
        path.write_text(textwrap.dedent(_VECTORS), encoding="utf-8", newline="\n")
        g = build_c_graph(analyze_c_unit(path, root=tmp_path, gnu_extensions=gnu), root=tmp_path)
        assert values(g) == {"VS": 4, "CS": 16}
        names = sorted(d.get("name") for _, d in g.nodes(data=True) if d["kind"] == M.OPE and d.get("type") == "Builtin")
        assert names == ["__builtin_convertvector", "__builtin_convertvector", "__builtin_shufflevector"]
    g = graph_of(tmp_path, "typedef float v4sf __attribute__((vector_size(16)));\n"
                           "void f(void) { v4sf v = (v4sf){1, 2, 3, 4}; (void)v; }\n")
    items = [d for _, d in g.nodes(data=True) if d["kind"] == M.NUM]
    assert len(items) == 4 and not any(d.get("excess") for d in items)


@pytest.mark.parametrize("text, error", [
    ("typedef float v4sf __attribute__((vector_size(16)));\nv4sf f(int c) { return __builtin_convertvector(c, v4sf); }\n",
     "2:24: first argument to __builtin_convertvector must be a vector"),
    ("typedef int v4si __attribute__((vector_size(16)));\nv4si f(v4si a, v4si b) { return __builtin_shufflevector(a, b, 0, 8, 2, 7); }\n",
     "2:33: index for __builtin_shufflevector must be less than the total number of vector elements"),
    ("typedef int v4si __attribute__((vector_size(16)));\nv4si x = { [1] = 1 };\n",
     "2:6: initialization of non-aggregate type"),
    ("typedef int v4si __attribute__((vector_size(16)));\nint n = ((v4si){1,2,3,4})[1];\n",
     "2:9: initializer element is not a compile-time constant"),
])
def test_vector_errors(tmp_path, text, error):
    both(tmp_path, text, error)


def test_vector_excess_is_pedantic(tmp_path):
    text = "typedef float v4sf __attribute__((vector_size(16)));\nv4sf g = {1, 2, 3, 4, 5};\n"
    assert first_error(tmp_path, text) is None
    assert first_error(tmp_path, text, gnu=False).startswith("2:23: excess elements in vector initializer")


# -- R16 / R17: attributes ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, error", [
    ("void release(long *p);\nint work(int n) {\n  int a __attribute__((cleanup(release))) = n;\n  return a;\n}\n",
     "3:32: 'cleanup' function 'release' parameter has type 'long *' which is incompatible with type 'int *'"),
    ("void release(int *p, int q);\nvoid f(void) { int x __attribute__((cleanup(release))) = 0; (void)x; }\n",
     "2:45: 'cleanup' function 'release' must take 1 parameter"),
    ("void release(int *p);\nvoid f(void) { int x __attribute__((cleanup((release)))); }\n",
     "2:45: 'cleanup' argument is not a function"),
    ("int v;\nstatic int x __attribute__((cleanup(v)));\n", None),         # (not a local: the attribute is ignored)
    ("void release(long *p);\nvoid f(void) { struct X a __attribute__((cleanup(release))); }\n",
     "2:50: 'cleanup' function"),                                        # (before the incomplete type)
    ("__attribute__((format(printf, 3, 4))) int bad_log(const char *fmt, ...);\n",
     "1:16: 'format' attribute parameter 2 is out of bounds"),
    ("int f(int x, ...) __attribute__((format(printf, 1, 2)));\n", "1:34: format argument not a string type"),
    ("int f(const char *fmt, ...) __attribute__((format(printf, 1, 3)));\n",
     "1:44: 'format' attribute parameter 3 is out of bounds"),
    ("void h(int *a, int b) __attribute__((nonnull(1, 3)));\n", "1:38: 'nonnull' attribute parameter 2 is out of bounds"),
    ("void *m(float n) __attribute__((alloc_size(1)));\n",
     "1:44: 'alloc_size' attribute argument may only refer to a function parameter of integer type"),
    ("void s(int, ...) __attribute__((sentinel(0, 2)));\n", "1:33: 'sentinel' parameter 2 not 0 or 1"),
    ("int v __attribute__((aligned(3)));\n", "1:22: requested alignment is not a power of 2"),
    ("struct S { char c; } __attribute__((aligned(3)));\n", "1:37: requested alignment is not a power of 2"),
    ("void f(void) { int x __attribute__((section(\"a\"))); }\n", "1:37: 'section' attribute only applies to"),
    ("int x __attribute__((section(1)));\n", "1:30: expected string literal as argument of 'section' attribute"),
    ("int x __attribute__((section(\"a\\x41\")));\n", "1:32: invalid escape sequence"),
    ("int f(void) __attribute__((alias(\"g\"))); int f(void) { return 0; }\n", "1:46: redefinition of 'f'"),
    ("static int v __attribute__((weakref));\n", "1:29: weakref declaration of 'v' must also have an alias attribute"),
    ("void f(void) __attribute__((hot, cold));\n", "1:34: 'cold' and 'hot' attributes are not compatible"),
    ("void *f(int) __attribute__((malloc(1)));\n", "1:29: 'malloc' attribute takes no arguments"),
    ("void *f(int) __attribute__((malloc(free)));\n", "1:36: "),        # (`free` names nothing: parsed first)
    ("void f(void) __attribute__((target_clones(\"avx2\")));\n", "1:29: 'target_clones' multiversioning requires"),
    ("void f(void) __attribute__((unknown_attr(a, undeclared)));\n", "1:45: use of undeclared identifier 'undeclared'"),
    ("void f(void) __attribute__((unknown_attr(undeclared)));\n", None),
    ("void f(int a __attribute__((format(printf, 1, 2))));\n", None),      # (a parameter: a warning)
    ("void f(void) __attribute__((regparm(7)));\n", "1:29: 'regparm' parameter must be between 0 and 6 inclusive"),
])
def test_attributes(tmp_path, text, error):
    both(tmp_path, text, error)


def test_regparm_is_an_error_on_arm(tmp_path, monkeypatch):
    monkeypatch.setenv("ORION_CLANG_TARGET", "aarch64-linux-gnu")
    assert first_error(tmp_path, "void f(int) __attribute__((regparm(1)));\n").startswith(
        "1:28: 'regparm' is not valid on this platform")


# -- R18: array designators --------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, gnu_error, strict_error", [
    ("void f(int n){ int a[4] = { [n] = 1 }; }\n", "1:30: expression is not an integer constant expression",
     "1:30: expression is not an integer constant expression"),
    ("void f(void){ const int k = 1; int a[4] = { [k] = 1 }; }\n", None,
     "1:46: expression is not an integer constant expression; folding it to a constant is a GNU extension"),
    ("void f(int n){ int a[4] = { [n] = undeclared }; }\n", "1:30: expression is not an integer constant expression",
     "1:30: expression is not an integer constant expression"),     # (before the delayed typo of its value)
    ("void f(int n){ int a[4] = { [n] = 1, [5] = 2 }; }\n", "1:30: expression is not an integer constant expression",
     "1:30: expression is not an integer constant expression"),     # (before the list is checked)
    ("enum { E = 2 }; void f(void){ int a[4] = { [E] = 1, [3 ... 2] = 2 }; }\n",
     "1:56: array designator range [3, 2] is empty", "1:56: use of GNU array range extension"),
])
def test_array_designators(tmp_path, text, gnu_error, strict_error):
    for gnu, error in ((True, gnu_error), (False, strict_error)):
        found = first_error(tmp_path, text, gnu)
        if error is None:
            assert found is None, found
        else:
            assert found is not None and found.split(": ", 1)[0] == error.split(": ", 1)[0], (gnu, found)


# -- R20 / R12: the order of errors before a later syntax error -----------------------------------------------------
@pytest.mark.parametrize("text, error", [
    ("int a[1][] = 0;\nint b = [;\n", "1:6: array has incomplete element type"),
    ("void f(void) { int g(a); }\nint zz = [;\n", "1:22: a parameter list without types is only allowed"),
    ("void f15(register int (*p)[restrict 3]);\nint zz = [;\n", "1:27: array qualifiers and static require"),
    ("void f(int n) { goto l; int a[n]; l: ; }\nint zz = [;\n", "1:17: cannot jump from this goto statement"),
    ("struct S s;\nint zz = [;\n", "2:10: unexpected '['"),        # (the tentative definition: at the end)
])
def test_errors_before_a_later_syntax_error(tmp_path, text, error):
    found = first_error(tmp_path, text)
    assert found is not None and found.split(": ", 1)[0] == error.split(": ", 1)[0], found


def test_lexical_pedantic_before_a_later_syntax_error(tmp_path):
    # (Clang -pedantic-errors: "multi-line // comment" is reported where the comment is, before a later syntax error)
    text = "int f(int a) { // comment \\\n continues here f(1);\n return a; }\nint zz = [;\n"
    found = first_error(tmp_path, text, gnu=False)
    assert found is not None and found.startswith("1:27: "), found


@pytest.mark.parametrize("text, error", [
    ("enum { A = 4294967295u, B = 0x };\n", "1:8: ISO C restricts enumerator values to range of 'int'"),
    ("int g;\nenum { A = sizeof((char[]){ { \"x\" } }), B = 0b101 };\nint zz = [;\n", "2:31: incompatible pointer"),
])
def test_strict_order_before_a_later_error(tmp_path, text, error):
    found = first_error(tmp_path, text, gnu=False)
    assert found is not None and found.startswith(error), found


# -- R21: typeof in a prototype's parameters --------------------------------------------------------------------
def test_typeof_in_prototype_parameters_is_a_node(tmp_path):
    g = graph_of(tmp_path, """\
        int g;
        void p(__typeof__(g) x);
        int t(__typeof__(g) y) { return y; }
        """)
    uses = sorted((d["line"], d["col"]) for _, d in g.nodes(data=True) if d["kind"] == M.USE and d.get("name") == "g")
    assert uses == [(2, 19), (3, 18)]
