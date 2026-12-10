"""Clang's Sema rejections that need types (docs/specs/c-property-graph-spec.md §12.17.1): conversions as by
assignment (-Wint-conversion and the pointer conversions), redeclarations (C17 6.2.7), operand types, declarator
shapes, incomplete types, initializers, designators, `_Generic`, `_Atomic`, `_Alignas`, and the place of Clang's
"expected ';'" (the end of the previous token).  Every case states Orion's verdict (accepted, or the first error's
line and column) in both modes; when clang is installed it is compared with clang's too, mechanically."""
import re
import shutil
import subprocess
import textwrap

import pytest

from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit

GNU = ["--target=x86_64-linux-gnu", "-std=c17", "-fgnu-keywords"]
STRICT = ["--target=x86_64-linux-gnu", "-std=c17", "-pedantic-errors"]

# (source, GNU verdict, strict verdict): None = accepted, (line, column) = the first error
CASES = [
    # conversions
    ("int *p = 5;", (1, 6), (1, 6)),
    ("int *p = 0; int *q = (void *)0; char c = 0; _Bool b; int *r; void f(void){ b = r; }", None, None),
    ("int a; int *q = &a; void f(void){ int x = q; }", (1, 39), (1, 39)),
    ("void g(int *); void h(void){ g(1); }", (1, 32), (1, 32)),
    ("int *f(void){ return 3; }", (1, 22), (1, 22)),
    ("long l; int *p = &l;", None, (1, 14)),
    ("const int *c; int *d; void f(void){ d = c; }", None, (1, 39)),
    ("char *p; unsigned char *q; void f(void){ p = q; }", None, (1, 44)),
    ("int k(int); int (*fp)(long) = k;", (1, 19), (1, 19)),
    ("struct S{int a;} s; struct T{int a;} t; void f(void){ s = t; }", (1, 57), (1, 57)),
    ("float fl; int *p; void f(void){ fl = p; }", (1, 36), (1, 36)),
    ("int (*fp)(int); void f(void){ fp = (void *)0; fp = 0; }", None, None),
    # lvalues and operands
    ("const int c = 1; void f(void){ c = 2; }", (1, 34), (1, 34)),
    ("int a[3], b[3]; void f(void){ a = b; }", (1, 33), (1, 33)),
    ("int x; void f(void){ 5 = x; }", (1, 24), (1, 24)),
    ("struct S{int a;} s; void f(void){ s + 1; }", (1, 37), (1, 37)),
    ("int *p; long *q; long f(void){ return p - q; }", (1, 41), (1, 41)),
    ("int x; void f(void){ x(); }", (1, 23), (1, 23)),
    ("void g(int, int); void f(void){ g(1); }", (1, 36), (1, 36)),
    ("void g(int); void f(void){ g(1, 2); }", (1, 33), (1, 33)),
    ("struct S{int a;} s; void f(void){ s.b = 1; }", (1, 37), (1, 37)),
    ("int x; void f(void){ x[0] = 1; }", (1, 23), (1, 23)),
    ("struct S{int a;} s; void f(void){ if (s) ; }", (1, 35), (1, 35)),
    ("int *p; long *q; int f(void){ return p == q; }", None, (1, 40)),
    # redeclarations
    ("int f(void); long f(void);", (1, 19), (1, 19)),
    ("int f(int); int f(a) int a; { return a; }", None, None),
    ("int f(a) int a; { return a; } int f(long);", (1, 35), (1, 35)),
    ("int x; long x;", (1, 13), (1, 13)),
    ("extern int a[]; int a[3]; extern int a[];", None, None),
    ("int a1[3]; extern int a1[4];", (1, 23), (1, 23)),
    ("static int x; int x;", (1, 19), (1, 19)),
    ("int f(void){ return 0; } int f(void){ return 1; }", (1, 30), (1, 30)),
    ("void f(int a){ int a; }", (1, 20), (1, 20)),
    ("enum E{A,B}; enum E f(void); unsigned f(void);", None, None),
    # declarations (audit 5)
    ("struct D { int w : 33; };", (1, 16), (1, 16)),
    ("struct S { int a; int a; };", (1, 23), (1, 23)),
    ("int f(void)[3];", (1, 6), (1, 6)),
    ("void a[3];", (1, 7), (1, 7)),
    ("struct U; void f(void){ struct U x; }", (1, 34), (1, 34)),
    ("int x; int y = x + 1;", (1, 18), (1, 18)),
    ("const int k = 2; int y = k; int a[4]; int *p = &a[2] + 1;", None, None),
    ("int a[3] = { [3] = 1 };", (1, 15), (1, 15)),
    ("int a = _Generic(1, int: 1, signed int: 2);", (1, 29), (1, 29)),
    ("_Alignas(1) int under;", (1, 1), (1, 1)),
    ("struct S { int a; }; union S *p;", (1, 22), (1, 22)),
    ("void f(int n){ switch (n) { int v[n]; default: ; } }", (1, 39), (1, 39)),
    # the second round: _Atomic, builtins, incomplete values
    ("struct S { int a; }; _Atomic struct S s; int f(void){ return s.a; }", (1, 63), (1, 63)),
    ("_Atomic int x; int *p = &x;", None, (1, 21)),
    ("void f(void){ __builtin_nonexistent(1); }", (1, 15), (1, 15)),
    ("int f(void){ return __builtin_expect(1, 1); }", None, None),
    ("void f(void){ __builtin_prefetch(0, 2, 0); }", (1, 15), (1, 15)),
    ("struct S; void f(struct S *p){ *p; }", (1, 32), (1, 32)),
    ("struct S; void f(struct S *p){ p + 1; }", (1, 34), (1, 34)),
    ("union U { int a; char b; }; union U u = { .a = 1, .b = 2 };", None, None),
    # "expected ';'" at the end of the previous token
    ("int f(void) { int x = 1 2; return x; }", (1, 24), (1, 24)),
    ("int f(void) { return 1 2; }", (1, 23), (1, 23)),
    ("int x int y;", (1, 6), (1, 6)),
    ("int f(void) { for (int i = 0 i < 3; i++) ; return 0; }", (1, 30), (1, 30)),
    ("int f(int c) { return c ? 1 2; }", (1, 29), (1, 29)),
    ("#define F(a) (a)\nint f(void) { int x = F(1) 2; return x; }", (2, 27), (2, 27)),
    ("#define TWO 1 2\nint f(void) { int x = TWO; return x; }", (2, 23), (2, 23)),
]


def orion(path, gnu):
    try:
        unit = analyze_c_unit(path, include_dirs=[path.parent], root=path.parent, gnu_extensions=gnu)
        build_c_graph(unit, root=path.parent)
        return None
    except Exception as error:      # noqa: BLE001
        m = re.search(r":(\d+):(\d+): ", str(error).splitlines()[0])
        assert m, error
        return int(m[1]), int(m[2])


def clang(path, flags):
    run = subprocess.run(["clang", *flags, "-fsyntax-only", "-fno-color-diagnostics", "-fno-caret-diagnostics",
                          str(path)], capture_output=True, text=True)
    for line in run.stderr.splitlines():
        m = re.match(r".*?:(\d+):(\d+): (?:fatal )?error: ", line)
        if m:
            return int(m[1]), int(m[2])
    return None


@pytest.mark.parametrize("source,gnu,strict", CASES, ids=[c[0][:40] for c in CASES])
def test_verdict(tmp_path, source, gnu, strict):
    path = tmp_path / "t.c"
    path.write_text(textwrap.dedent(source) + "\n", encoding="utf-8")
    assert orion(path, True) == gnu
    assert orion(path, False) == strict
    if shutil.which("clang"):
        assert clang(path, GNU) == gnu
        assert clang(path, STRICT) == strict


def test_lenient_tier_accepts_int_conversion(tmp_path):
    """-Wno-error=int-conversion / incompatible-pointer-types (the lenient tier, GNU mode only)."""
    path = tmp_path / "t.c"
    path.write_text("int *p = 5; int k(int); int (*fp)(long) = k; void f(void){ __builtin_nonexistent(1); }\n",
                    encoding="utf-8")
    unit = analyze_c_unit(path, root=tmp_path, lenient=True)
    build_c_graph(unit, root=tmp_path)
    with pytest.raises(ValueError, match=r"t\.c:1:6: incompatible integer to pointer"):
        build_c_graph(analyze_c_unit(path, root=tmp_path), root=tmp_path)
