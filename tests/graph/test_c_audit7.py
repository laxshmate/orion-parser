"""Regressions for the seventh independent audit of the C analysis, Maker F's items (2026-12-11,
docs/specs/c-property-graph-spec.md §6.2, §12.20): noreturn from the callee's function type (R4), enumerations with a
fixed underlying type (R7), arrays of an incomplete type in parameters (R8), nested function definitions (R9), a
UCN pasted by ## in the strict mode (R10), an implicit function declaration as the previous declaration of a later
one (K1), Clang's delayed report of an undeclared identifier.  Places and values are clang 18's, checked by hand
here; the mechanical comparison is tests/conformance/c_pedantic/a7_* and the audit-7 harness."""
import pytest

from orionparser.graph import model as M
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

from test_c_builder import find, graph_of, var


def build(tmp_path, text, gnu=True, lenient=False, name="t.c"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    unit = analyze_c_unit(path, include_dirs=[tmp_path], root=tmp_path, gnu_extensions=gnu, lenient=lenient)
    return build_c_graph(unit, root=tmp_path)


def first_error(tmp_path, text, gnu=True, lenient=False):
    """(line, col, message) of the first error, or None when the file is accepted."""
    try:
        build(tmp_path, text, gnu=gnu, lenient=lenient)
    except Exception as error:      # noqa: BLE001 - CParseError, SemanticError, ValueError
        import re
        m = re.search(r":(\d+):(\d+): (.*)", str(error).splitlines()[0])
        return (int(m[1]), int(m[2]), m[3]) if m else str(error)
    return None


def noreturn_lines(g):
    """Lines of the calls that end their block (Call.noreturn)."""
    return sorted(d["line"] for _, d in g.nodes(data=True) if d["kind"] == M.CALL and d.get("noreturn"))


# -- R4: noreturn from the callee's type ----------------------------------------------------------------------
NORETURN_FORMS = """\
typedef void nr_fn(void) __attribute__((noreturn));
typedef void (*nr_ptr)(void) __attribute__((noreturn));
typedef void (*pl_ptr)(void);
void plain(void);
_Noreturn void c11(void);
void gnu(void) __attribute__((noreturn));
__attribute__((noreturn)) void (*dspec)(void), (*dspec2)(void);
void (*after1)(void), (*after2)(void) __attribute__((noreturn));
pl_ptr viatd __attribute__((noreturn));
void (*arr[2])(void) __attribute__((noreturn));
nr_fn *getnr(void);
struct S { nr_ptr a; void (*b)(void) __attribute__((noreturn)); pl_ptr c; } st, *pst;
extern nr_fn stop;
nr_ptr np;
pl_ptr pp;
void t(int x, void (*cb)(void) __attribute__((noreturn))) {
  if (x == 1) np();
  if (x == 2) (*np)();
  if (x == 3) (&gnu)();
  if (x == 4) (*c11)();
  if (x == 5) ((void(*)(void))c11)();
  if (x == 6) ((void(*)(void))gnu)();
  if (x == 7) ((nr_ptr)plain)();
  if (x == 8) dspec2();
  if (x == 9) after1();
  if (x == 10) after2();
  if (x == 11) viatd();
  if (x == 12) arr[1]();
  if (x == 13) getnr()();
  if (x == 14) st.a();
  if (x == 15) pst->b();
  if (x == 16) st.c();
  if (x == 17) (x > 1 ? gnu : gnu)();
  if (x == 18) (x > 1 ? gnu : plain)();
  if (x == 19) (x > 1 ? c11 : c11)();
  if (x == 20) cb();
  if (x == 21) stop();
  if (x == 22) (*stop)();
  if (x == 23) (__extension__ c11)();
  if (x == 24) (x ? np : 0)();
  if (x == 25) (x ? np : pp)();
  if (x == 26) _Generic(0, int: c11)();
  if (x == 27) pp();
}
"""


def test_noreturn_comes_from_the_callee_type_as_clangs_cfg(tmp_path):
    g = build(tmp_path, NORETURN_FORMS)
    lines = noreturn_lines(g)
    base = NORETURN_FORMS.splitlines().index("void t(int x, void (*cb)(void) __attribute__((noreturn))) {") + 2
    taken = [n for n in range(1, 28) if base + n - 1 in lines]
    # (clang 18 DumpCFG: a NORETURN block for each of these; 5, 6 (explicit casts to a plain pointer), 9, 16, 18,
    # 19, 25 and 27 return)
    assert taken == [1, 2, 3, 4, 7, 8, 10, 11, 12, 13, 14, 15, 17, 20, 21, 22, 23, 24, 26]


def test_noreturn_cfg_reaches_exit_only(tmp_path):
    g = build(tmp_path, "typedef void nr_fn(void) __attribute__((noreturn));\nextern nr_fn stop;\n"
                        "int s1(void); int s2(void);\n"
                        "void t(int x) { if (x) { stop(); s1(); } s2(); }\n")
    call = next(n for n, d in g.nodes(data=True) if d["kind"] == M.CALL and d.get("callee_name") == "stop")
    flows = [(d["branch"], g.nodes[v]["kind"]) for _, v, d in g.out_edges(call, data=True) if d["layer"] == M.CFG]
    assert flows == [(M.NORETURN, M.EXIT)]


def test_noreturn_pointer_initialized_from_a_plain_function_is_rejected(tmp_path):
    text = "void plain(void);\nvoid (*q)(void) __attribute__((noreturn)) = plain;\n"
    assert first_error(tmp_path, text)[:2] == (2, 8)
    assert "__attribute__((noreturn))" in first_error(tmp_path, text)[2]
    assert first_error(tmp_path, text, lenient=True) is None        # (-Wno-error=incompatible-pointer-types)
    assert first_error(tmp_path, "void knr();\nvoid (*q)(void) __attribute__((noreturn)) = knr;\n") is None


@pytest.mark.parametrize("text, where", [
    ("[[noreturn]] typedef void fn(void);\n", (1, 3)),
    ("struct S { [[noreturn]] void (*m)(void); };\n", (1, 14)),
    ("void q(void (*p [[noreturn]])(void));\n", (1, 19)),
    ("typedef void fn_t(void); [[noreturn]] fn_t f;\n", None),
    ("void (*a4)(void) [[gnu::noreturn]];\n", None),
    ("void [[gnu::noreturn]] (*a8)(void);\n", (1, 8)),
])
def test_c23_noreturn_appertains_to_functions(tmp_path, text, where):
    found = first_error(tmp_path, text)
    assert (found[:2] if found else None) == where


# -- R7: fixed underlying types ----------------------------------------------------------------------------------
def test_fixed_enumeration_types_values_and_sizes(tmp_path):
    g = graph_of(tmp_path, """\
        enum E : unsigned char { A = 1, B = 255 };
        enum F : signed char { C = -1 };
        enum G : unsigned { D = -1 };
        typedef long L;
        enum H : L { X };
        enum P : short;
        enum { SE = sizeof(enum E), SA = sizeof(A), SH = sizeof(enum H), SP = sizeof(enum P), K = (enum F)200,
               GA = _Generic(A, unsigned char: 1, default: 0), PR = _Generic(+A, int: 1, default: 0) };
        struct S { enum E b : 8; char c; };
        enum { SS = sizeof(struct S) };
        """)
    values = {d["name"]: d.get("value") for _, d in g.nodes(data=True) if d.get("role") == "enumerator"}
    assert values == {"A": 1, "B": 255, "C": -1, "D": 4294967295, "X": 0, "SE": 1, "SA": 1, "SH": 8, "SP": 2,
                      "K": -56, "GA": 1, "PR": 1, "SS": 2}
    types = {d["name"]: d.get("fixed_type") for _, d in g.nodes(data=True) if d["kind"] == M.TYPE
             and d.get("category") == "enum" and d.get("name")}
    assert types == {"E": "unsigned char", "F": "signed char", "G": "unsigned int", "H": "long", "P": "short"}


@pytest.mark.parametrize("text, gnu, where", [
    ("enum E : unsigned char { A };\n", True, None),
    ("enum E : unsigned char { A };\n", False, (1, 8)),                 # fixed-enum-extension, at the ':'
    ("enum E : int x;\n", True, (1, 8)),                               # -Welaborated-enum-base
    ("enum : int x;\n", True, (1, 12)),                                # unnamed enumeration must be a definition
    ("enum : int;\n", False, (1, 6)),
    ("enum E : unsigned char { A = 256 };\n", True, (1, 26)),
    ("enum E : unsigned char { A = 255, B };\n", True, (1, 35)),
    ("enum E : float { A };\n", True, (1, 10)),
    ("enum E : int; enum E : long { X };\n", True, (1, 20)),
    ("enum E : int; enum E { X };\n", True, (1, 20)),
    ("enum E { X }; enum E : int;\n", True, (1, 20)),
    ("enum E { A }; struct S { enum E : 3; };\n", True, None),          # a bit-field
    ("enum E {Z}; typedef int T; struct S { enum E : T; };\n", True, (1, 44)),
    ("enum E { A }; int g(enum E e) { return _Generic(e, enum E: 1, default: 0); }\n", True, None),
    ("struct S { enum E : int; };\n", True, None),
    ("enum E : struct S { int a; } { A };\n", True, (1, 10)),
    ("enum E : enum F { X } { A };\n", False, (1, 22)),
])
def test_fixed_enumeration_errors_where_clang_reports_them(tmp_path, text, gnu, where):
    found = first_error(tmp_path, text, gnu=gnu)
    assert (found[:2] if found else None) == where


# -- R8: parameters of an incomplete array type ------------------------------------------------------------------
@pytest.mark.parametrize("text, where", [
    ("struct S;\nvoid f(struct S a[]);\n", (2, 18)),
    ("struct S; void f(struct S[]);\n", (1, 26)),
    ("struct S; void f(int x, struct S a[]);\n", (1, 35)),
    ("struct S; void (*fp)(struct S a[]);\n", (1, 32)),
    ("struct S; typedef void T(struct S a[]);\n", (1, 36)),
    ("struct S; int k = sizeof(void (*)(struct S[]));\n", (1, 43)),
    ("struct S; void f(void (*g)(struct S a[]));\n", (1, 38)),
    ("void f(void a[]);\n", (1, 14)),
    ("void f(int a[][]);\n", (1, 13)),
    ("enum E; void f(enum E a[]);\n", (1, 24)),
    ("struct S; void f(a) struct S a[]; { }\n", (1, 31)),
    ("struct S; void f(struct S *a[]);\n", None),
    ("struct S; void f(struct S s); void g(struct S s) { }\n", (1, 47)),
    ("struct S; void f(struct S) { }\n", (1, 26)),
    ("void f(struct S a[], int x, int x);\n", (1, 18)),
    ("void f(int x, int x, struct S a[]);\n", (1, 19)),
])
def test_parameter_types_are_checked_as_clang_declares_them(tmp_path, text, where):
    found = first_error(tmp_path, text)
    assert (found[:2] if found else None) == where


# -- R9: nested function definitions -----------------------------------------------------------------------------
@pytest.mark.parametrize("gnu", [True, False])
@pytest.mark.parametrize("text, where", [
    ("void f(void) { int g(void) { return 0; } }\n", (1, 28)),
    ("void f(void) { int x, g(void) { return 0; } }\n", (1, 30)),
    ("void f(void) { int (*g)(void) { } }\n", (1, 30)),
    ("void f(void) { int (*g(void)) { } }\n", (1, 31)),
    ("void f(void) { for (int g(void) {;;) ; }\n", (1, 33)),
    ("void f(void) { int g(a) { } }\n", (1, 25)),
    ("void f(void) { int g(a); }\n", (1, 22)),
    ("void f(void) { int g(a) int a; { return 0; } }\n", (1, 22)),
])
def test_nested_function_definition_is_reported_at_its_brace(tmp_path, text, where, gnu):
    assert first_error(tmp_path, text, gnu=gnu)[:2] == where


# -- R10: a UCN pasted by ## -------------------------------------------------------------------------------------
UCN = "#define CAT(a, b) a##b\nint CAT(caf, \\u00e9) = 1;\nint sum(void) { return caf\\u00e9; }\n"


def test_pasted_ucn_identifier_is_another_identifier_in_the_strict_mode(tmp_path):
    assert first_error(tmp_path, UCN, gnu=True) is None                        # GCC: the same identifier
    assert first_error(tmp_path, UCN, gnu=False) == (3, 24, "use of undeclared identifier 'café'")
    same = "#define CAT(a, b) a##b\nint CAT(caf, \\u00e9) = 1;\nint sum(void) { return CAT(caf, \\u00e9); }\n"
    assert first_error(tmp_path, same, gnu=False) is None


# -- K1: an implicit declaration is a previous declaration -------------------------------------------------------
@pytest.mark.parametrize("text, where", [
    ("int t3(void) { return other(1); }\nlong other(int);\n", (2, 6)),
    ("int t3(void) { return other(1); }\nint other(int);\n", None),
    ("int t3(void) { return other(1); }\nint other(char);\n", (2, 5)),
    ("int t3(void) { return other(1); }\nstatic int other(int);\n", (2, 12)),
    ("int t3(void) { return other(1); }\nint other;\n", (2, 5)),
    ("int t3(void) { return other(1); }\ntypedef long other;\n", None),
    ("void f(void) { other(1); long other(int); }\n", (1, 31)),
])
def test_implicit_declaration_is_the_previous_declaration(tmp_path, text, where):
    found = first_error(tmp_path, text, lenient=True)
    assert (found[:2] if found else None) == where


# -- an undeclared identifier: Clang's delayed typo correction ----------------------------------------------------
@pytest.mark.parametrize("text, where", [
    ("int err = q + ;\n", (1, 15)),
    ("int f(void){ return q + ; }\n", (1, 25)),
    ("void f(void){ q + ; }\n", (1, 15)),                      # (a statement's first name: at once)
    ("int f(void){ return q 1; }\n", (1, 21)),
    ("int f(int x){ if (q + 1 { } }\n", (1, 19)),
    ("void f(void){ int a = (q) + ; }\n", (1, 24)),
    ("int g(int); void f(void){ int a = g(q) + ; }\n", (1, 42)),
    ("void f(void){ int a = (int)q + ; }\n", (1, 28)),
    ("int arr[3]; void f(void){ int a = arr[q] + ; }\n", (1, 39)),
    ("void f(void){ int a = q; int b = ; }\n", (1, 23)),
])
def test_undeclared_identifier_after_an_error_in_its_expression(tmp_path, text, where):
    assert first_error(tmp_path, text)[:2] == where


def test_member_declarations_without_declarators(tmp_path):
    assert first_error(tmp_path, "struct S { enum F { A }; int x; };\n") is None
    assert first_error(tmp_path, "struct S { enum F { A }; int x; };\n", gnu=False)[:2] == (1, 12)
    assert first_error(tmp_path, "struct S { int : 3; };\n", gnu=False)[:2] == (1, 1)
    assert first_error(tmp_path, "struct S { enum { A }; int x; };\n", gnu=False) is None


# -- spec §3: #pragma once of a copy (GNU cpp: same size, time and contents; Clang: another file) ----------------
def test_pragma_once_copy_is_the_same_file_for_gnu_cpp_only(tmp_path):
    import os
    from orionparser.languages.c.preprocess import OrionCpp
    (tmp_path / "a.h").write_text("#pragma once\nint from_a;\n", newline="\n")
    (tmp_path / "b.h").write_text("#pragma once\nint from_a;\n", newline="\n")       # a copy
    (tmp_path / "c.h").write_text("#pragma once\nint from_c;\n", newline="\n")       # same size, other text
    for name in ("a.h", "b.h", "c.h"):
        os.utime(tmp_path / name, (1700000000, 1700000000))
    (tmp_path / "m.c").write_text('#include "a.h"\n#include "b.h"\n#include "c.h"\nint x;\n', newline="\n")

    def lines(pedantic):
        text = OrionCpp.select().preprocess(tmp_path / "m.c", include_dirs=[tmp_path], pedantic=pedantic).text
        return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert lines(False) == ["int from_a;", "int from_c;", "int x;"]                          # (wsl cpp -std=c17)
    assert lines("clang") == ["int from_a;", "int from_a;", "int from_c;", "int x;"]       # (clang -E)
    os.utime(tmp_path / "b.h", (1700000100, 1700000100))                                    # another time
    assert lines(False) == ["int from_a;", "int from_a;", "int from_c;", "int x;"]


# -- §12.8.1: asm operands and clobbers, indirect gotos (Clang's ActOnGCCAsmStmt, JumpScopeChecker) ----------------
@pytest.mark.parametrize("text, where", [
    ('void g(void); void f(void){ __asm__("" : "=r"(g)); }\n', (1, 47)),
    ('enum { E1 }; void f(void){ __asm__("" : "=r"(E1)); }\n', (1, 46)),
    ('void f(void){ const int c = 0; __asm__("" : "=r"(c)); }\n', (1, 50)),
    ('struct S { int bits : 3; } s; void f(void){ __asm__("" : "=m"(s.bits)); }\n', (1, 63)),
    ('void f(void){ int x; __asm__("" : "=r"(_Generic(0, int: 1, default: x))); }\n', (1, 40)),
    ('void f(void){ double d; __asm__("" : "=r"(__imag__ d)); }\n', (1, 43)),
    ('void f(void){ __asm__("" : : "m"(1)); }\n', (1, 34)),
    ('void f(void){ int x; __asm__("" : "=r"((int)x)); }\n', (1, 45)),
    ('void f(void){ int x; __asm__("" : "=r"((long)x)); }\n', (1, 40)),
    ('void f(long a) { __asm__("" : "=r"((int)a)); }\n', (1, 36)),
    ('void f(void){ __asm__("" ::: "notareg"); }\n', (1, 30)),
    ('void f(void){ __asm__("" ::: "memory", "%rax", "0x1", "164", "unwind"); }\n', None),
    ('void f(void){ __asm__("" ::: "165"); }\n', (1, 30)),
    ('void f(int n){ void *p = &&L; goto *p; { int a[n]; L: ; } }\n', (1, 31)),
    ('void f(int n){ goto *(void *)0; }\n', (1, 16)),
])
def test_asm_operands_clobbers_and_indirect_gotos(tmp_path, text, where):
    found = first_error(tmp_path, text)
    assert (found[:2] if found else None) == where


def test_noreturn_goes_on_the_function_chunk_nearest_the_name(tmp_path):
    # (clang: getfp is 'void (*(void) __attribute__((noreturn)))(void)': its own call is noreturn, not the pointer's)
    g = build(tmp_path, "void (*getfp(void))(void) __attribute__((noreturn));\n"
                        "void (*getp(void))(void);\n"
                        "void t(int x) {\n  if (x) getfp();\n  if (x > 1) getp()();\n}\n")
    assert noreturn_lines(g) == [4]


@pytest.mark.parametrize("target, clobbers, where", [
    # (clang 18 --target=…: the first unknown register name, at its string; c_asm_registers.py is made from clang)
    ("arm-linux-musleabi", '"r0", "d31", "q15", "s3", "lr", "%r12", "#sp", "95", "memory", "cc"', None),
    ("arm-linux-musleabi", '"x0"', (1, 30)),
    ("arm-linux-musleabi", '"96"', (1, 30)),
    ("aarch64-linux-gnu", '"x0", "w30", "z31", "p15", "pn3", "zt0", "za", "%v7", "225", "fp"', None),
    ("aarch64-linux-gnu", '"226"', (1, 30)),
    ("aarch64-linux-gnu", '"rax"', (1, 30)),
    ("x86_64-linux-gnu", '"r16"', (1, 30)),
    ("x86_64-linux-gnu", '"x0"', (1, 30)),
])
def test_asm_clobbers_of_each_target(tmp_path, monkeypatch, target, clobbers, where):
    monkeypatch.setenv("ORION_CLANG_TARGET", target)
    found = first_error(tmp_path, 'void f(void){ __asm__("" ::: ' + clobbers + '); }\n')
    assert (found[:2] if found else None) == where
