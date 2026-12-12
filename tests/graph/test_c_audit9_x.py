"""Regressions for the ninth independent audit of the C analysis, Maker X's items (2026-12-13,
docs/specs/c-property-graph-spec.md §12.22.12): the result types of vector comparisons and of the logical operators of
ext vectors (Sema::GetSignedVectorType), the attributes vector_size / ext_vector_type / mode / aligned written before
the type specifier (they apply to the specifier, each declarator then derives from it, and an attribute inside a type
name stays there), excess elements of a vector initializer, which vector expressions are constant initializers, and
the warnings -Wvector-conversion and -Wbitfield-constant-conversion (a `#pragma clang diagnostic error` makes them
errors).  Every expectation is the place Clang 18.1.8 reports ("line:col", or "ok"; -std=c17; GNU mode without, strict
mode with -pedantic-errors), measured with the three targets x86_64-linux-gnu, arm-linux-musleabi, aarch64-linux-gnu
(a single x86_64 entry: the same on the three)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SRC = str(Path(__file__).resolve().parents[2] / "src")
RUN = """
import json, re, sys
from pathlib import Path
from orionparser.graph.c_builder import build_c_graph
from orionparser.languages.c.source_map import analyze_c_unit
out = []
for name in json.load(open(sys.argv[1])):
    p = Path(name).resolve()
    try:
        build_c_graph(analyze_c_unit(p, include_dirs=[p.parent], root=p.parent, gnu_extensions=sys.argv[2] == "gnu"),
                      root=p.parent)
        out.append("ok")
    except Exception as e:
        m = re.search(r":(\\d+):(\\d+): ", str(e))
        out.append(f"{m[1]}:{m[2]}" if m else "?" + str(e)[:80])
print(json.dumps(out))
"""


def first_errors(tmp_path, texts, mode, target):
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{target[:3]}_{target[-3:]}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{target}_{len(texts)}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


# group -> [(source, {target: (GNU, strict)})]
CASES = {
    'a': [
        ('typedef long V __attribute__((vector_size(32))); typedef long long W __attribute__((vector_size(32)));\nV a;\n_Static_assert(__builtin_types_compatible_p(__typeof__(a == a), W), "");\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:16', '3:16'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef int v4si __attribute__((vector_size(16)));\nint x = _Generic((v4si){0}==(v4si){0}, v4si:1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('2:18', '2:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef float F __attribute__((vector_size(16))); typedef long L __attribute__((vector_size(16)));\nF a;\n_Static_assert(__builtin_types_compatible_p(__typeof__(a < a), L), "");\n', {'x86_64-linux-gnu': ('3:16', '3:16'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:16', '3:16')}),
        ('typedef char V __attribute__((vector_size(8))); typedef signed char S __attribute__((vector_size(8)));\nV a;\nint x = _Generic(a == a, S: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef char V __attribute__((vector_size(8)));\nV a;\nint x = _Generic(a == a, V: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned char V __attribute__((ext_vector_type(4))); typedef char C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(!a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned char V __attribute__((ext_vector_type(4))); typedef char C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(a && a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((ext_vector_type(2))); typedef long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a || 1, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((ext_vector_type(2))); typedef long long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a || 1, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:18', '3:18')}),
        ('typedef double V __attribute__((vector_size(16))); typedef long long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a != 1, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef double V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a != 1, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef float V __attribute__((ext_vector_type(4))); typedef int C __attribute__((ext_vector_type(4)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((vector_size(16))); typedef int C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(__builtin_isfpclass(a, 3), C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18'), 'arm-linux-musleabi': ('ok', 'ok'), 'aarch64-linux-gnu': ('3:18', '3:18')}),
        ('typedef short V __attribute__((vector_size(8))); typedef short C __attribute__((vector_size(8)));\nV a;\nint x = _Generic(1 >= a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef unsigned long V __attribute__((vector_size(16)));\nV a; typedef long C __attribute__((vector_size(16)));\nC c = a <= a;\n', {'x86_64-linux-gnu': ('3:7', '3:7'), 'arm-linux-musleabi': ('3:9', '3:9'), 'aarch64-linux-gnu': ('3:7', '3:7')}),
        ('typedef unsigned long V __attribute__((vector_size(16)));\nV a; typedef unsigned long C __attribute__((vector_size(16)));\nC c = a <= a;\n', {'x86_64-linux-gnu': ('3:7', '3:7')}),
        ('typedef float V __attribute__((ext_vector_type(3))); typedef int C __attribute__((ext_vector_type(3)));\nV a; C c;\nvoid f(void) { c = a > a; c = !a; c = a && 0; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef float V __attribute__((ext_vector_type(3))); typedef long C __attribute__((ext_vector_type(3)));\nV a; C c;\nvoid f(void) { c = a > a; }\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef long long V __attribute__((ext_vector_type(2))); typedef long C __attribute__((ext_vector_type(2)));\nV a;\nint x = _Generic(a == a, C: 1);\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:18', '3:18'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef long C __attribute__((vector_size(16)));\nV a;\nint x = _Generic(a == a, C: 1);\n', {'x86_64-linux-gnu': ('3:18', '3:18')}),
        ('typedef int V __attribute__((vector_size(16)));\nV a;\nint x = sizeof(a == a) + _Generic(a < 1, V: 1);\nvoid f(void) { V b = (a == a) & (a > 0); (void)b; }\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('3:35', '3:35'), 'aarch64-linux-gnu': ('ok', 'ok')}),
    ],
    'c': [
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long *p, q, r[3]; V *p; V q; V r[3];\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nlong long a, __attribute__((vector_size(16))) b; long long a; V b;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nlong long a __attribute__((vector_size(16))), b; V a; long long b;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint n = sizeof(__attribute__((vector_size(16))) long long *), m = sizeof(VI); int n, m;\n_Static_assert(sizeof(__attribute__((vector_size(16))) long long *) == sizeof(void*), "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint k[sizeof(__attribute__((vector_size(16))) int)]; int k[16];\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint f(__attribute__((vector_size(16))) int x); int f(VI x);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint f(__attribute__((vector_size(16))) int x, int y); int f(VI x, int y);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint f(int y, __attribute__((vector_size(16))) int *x); int f(int y, VI *x);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nlong long g = (long long)(__attribute__((vector_size(16))) long long *)0; long long g;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nvoid h(void) { int z = sizeof(__attribute__((vector_size(16))) int); z = 1; VI w = (__attribute__((vector_size(16))) int){1}; (void)w; (void)z; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nvoid h(void) { __attribute__((vector_size(16))) long long *p, q; V *p2 = p; V q2 = q; (void)p2; (void)q2; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nstruct S { __attribute__((vector_size(16))) long long a, *b; int c; }; void h(struct S s) { V x = s.a; V *y = s.b; int z = s.c; (void)x; (void)y; (void)z; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\ntypedef __attribute__((vector_size(16))) int A2[2]; _Static_assert(sizeof(A2) == 32, ""); A2 *pa; VI (*pa)[2];\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\ntypedef __attribute__((vector_size(16))) int (*FP)(int); FP fp; VI (*fp)(int);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\ntypedef int __attribute__((ext_vector_type(4))) *EP; typedef int E4 __attribute__((ext_vector_type(4))); EP ep; E4 *ep;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((ext_vector_type(2))) float *fp2; typedef float F2 __attribute__((ext_vector_type(2))); F2 *fp2;\n', {'x86_64-linux-gnu': ('2:16', '2:16')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((mode(DI))) int *p1;\n', {'x86_64-linux-gnu': ('2:16', '2:16')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint __attribute__((mode(DI))) a, b; _Static_assert(sizeof(b) == 8, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint *p8 __attribute__((vector_size(16)));\n', {'x86_64-linux-gnu': ('2:24', '2:24')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint g14(int) __attribute__((vector_size(16)));\n', {'x86_64-linux-gnu': ('2:29', '2:29')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((aligned(32))) int *p6, p7; _Static_assert(_Alignof(p6) == 32 && _Alignof(p7) == 32 && sizeof(p7) == 4, "");\n', {'x86_64-linux-gnu': ('ok', '2:58')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint x = _Generic((__attribute__((vector_size(16))) int *)0, VI *: 1); int y; int y;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint x = sizeof(__attribute__((vector_size(16))) int), y = 2; _Static_assert(sizeof(y) == 4, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__typeof__(__attribute__((vector_size(16))) int *) tp; VI *tp; int after; int after;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n_Alignas(__attribute__((vector_size(16))) int) int al; _Static_assert(sizeof(al) == 4 && _Alignof(al) == 16, "");\n', {'x86_64-linux-gnu': ('ok', '2:90'), 'arm-linux-musleabi': ('2:90', '2:90'), 'aarch64-linux-gnu': ('ok', '2:90')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nstatic const __attribute__((vector_size(16))) long long *const cp = 0; const V *const cp;\n', {'x86_64-linux-gnu': ('2:87', '2:87')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nextern __attribute__((vector_size(16))) long long arr[]; V arr[4];\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long fn(void); V fn(void);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long *fn2(int), v2; V *fn2(int); V v2;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nvoid k(int n, __attribute__((vector_size(16))) int a[n]); void k(int n, VI *a);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16)));\nint (*pf)(__attribute__((vector_size(16))) int); int (*pf)(VI); int tail; int tail;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\ntypedef __attribute__((vector_size(16))) long long *P; P f(void); V *f(void);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\ntypedef long long __attribute__((vector_size(16))) *P; P f(void); V *f(void);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\ntypedef long long *__attribute__((vector_size(16))) P; P f(void); V *f(void);\n', {'x86_64-linux-gnu': ('2:35', '2:35')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long *p; V *p;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long *p, q; V q;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long a[2]; V a[2];\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\nvoid g(__attribute__((vector_size(16))) long long *x); void g(V *x);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\nstruct S { __attribute__((vector_size(16))) long long *m; }; V *h(struct S s) { return s.m; }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\nint n = sizeof(__attribute__((vector_size(16))) long long *);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n_Static_assert(sizeof(*(__attribute__((vector_size(16))) long long *)0) == 16, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long (*fp)(void); V (*fp)(void);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\ntypedef __attribute__((vector_size(16))) int *PI; typedef int VI __attribute__((vector_size(16))); PI f(void); VI *f(void);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((vector_size(16))) long long **pp; V **pp;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\n__attribute__((aligned(16), vector_size(16))) long long *p; V *p;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\nstatic __attribute__((vector_size(16))) long long *p; static V *p;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16)));\nconst __attribute__((vector_size(16))) long long *p; const V *p;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
    ],
    'c2': [
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint __attribute__((ext_vector_type(4))) a;\n', {'x86_64-linux-gnu': ('2:20', '2:20')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nvoid f(int __attribute__((ext_vector_type(4))) p);\n', {'x86_64-linux-gnu': ('2:27', '2:27')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nstruct S { int __attribute__((ext_vector_type(4))) m; };\n', {'x86_64-linux-gnu': ('2:31', '2:31')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint n = sizeof(int __attribute__((ext_vector_type(4))));\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint k = sizeof((int __attribute__((ext_vector_type(4)))){1});\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nvoid g(void) { int __attribute__((ext_vector_type(4))) l; (void)l; }\n', {'x86_64-linux-gnu': ('2:35', '2:35')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\ntypedef int __attribute__((ext_vector_type(4))) *TP; TP tp; E4 *tp;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\n__attribute__((mode(DI))) int *p1;\n', {'x86_64-linux-gnu': ('2:16', '2:16')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint __attribute__((mode(DI))) *p2;\n', {'x86_64-linux-gnu': ('2:20', '2:20')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint *p3 __attribute__((mode(DI)));\n', {'x86_64-linux-gnu': ('2:24', '2:24')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint * __attribute__((mode(DI))) p4;\n', {'x86_64-linux-gnu': ('2:22', '2:22')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\ntypedef __attribute__((mode(DI))) int T5[2];\n', {'x86_64-linux-gnu': ('2:24', '2:24')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint __attribute__((mode(QI))) a6, b6; _Static_assert(sizeof(a6) == 1 && sizeof(b6) == 1, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint a7, b7 __attribute__((mode(QI))); _Static_assert(sizeof(a7) == 4 && sizeof(b7) == 1, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\n__attribute__((aligned(32))) int *p6; _Static_assert(_Alignof(p6) == 32, "");\n', {'x86_64-linux-gnu': ('ok', '2:54')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint * __attribute__((aligned(32))) p7; _Static_assert(_Alignof(p7) == 32, "");\n', {'x86_64-linux-gnu': ('ok', '2:55')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint a9, b9 __attribute__((vector_size(16))); VI b9; int a9;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nlong long c10 __attribute__((vector_size(16))), d10; _Static_assert(sizeof(d10) == 8, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nlong long a11, __attribute__((vector_size(16))) *b11;\n', {'x86_64-linux-gnu': ('2:31', '2:31')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint f12(int a, __attribute__((vector_size(16))) int b); int f12(int a, VI b);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint f13(int a __attribute__((vector_size(16))), int b); int f13(VI a, int b);\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint f14(int *a __attribute__((vector_size(16))));\n', {'x86_64-linux-gnu': ('2:31', '2:31')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nvoid f15(void) { int x = sizeof(__attribute__((vector_size(16))) int); _Static_assert(sizeof(x) == 4, ""); }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nvoid f16(void) { for (__attribute__((vector_size(16))) int *p = 0, q = {0}; p; ) { VI *r = p; VI s = q; (void)r; (void)s; } }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint f17(void) { return sizeof(int __attribute__((vector_size(16))) *); }\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\n_Static_assert(sizeof(__attribute__((vector_size(16))) int[2]) == 32, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\n_Static_assert(_Generic((__attribute__((vector_size(16))) int){0}, VI: 1), "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\n_Static_assert(_Alignof(__attribute__((vector_size(32))) int) == 32, "");\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('2:16', '2:16'), 'aarch64-linux-gnu': ('2:16', '2:16')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nstruct S20 { int a : 3, __attribute__((vector_size(16))) *b; };\n', {'x86_64-linux-gnu': ('2:40', '2:40')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nstruct S21 { __attribute__((vector_size(16))) int *a, b : 3; };\n', {'x86_64-linux-gnu': ('2:55', '2:55')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nstruct S22 { int a, b __attribute__((vector_size(16))); }; _Static_assert(sizeof(struct S22) == 32, "");\n', {'x86_64-linux-gnu': ('ok', 'ok'), 'arm-linux-musleabi': ('2:75', '2:75'), 'aarch64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nstruct S23 { int a[sizeof(__attribute__((vector_size(16))) int)]; int b; }; _Static_assert(sizeof(struct S23) == 68, "");\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\nint f24(int (*g)(__attribute__((vector_size(16))) int)); int f24(int (*g)(VI)); int z24; int z24;\n', {'x86_64-linux-gnu': ('ok', 'ok')}),
        ('typedef long long V __attribute__((vector_size(16))); typedef int VI __attribute__((vector_size(16))); typedef int E4 __attribute__((ext_vector_type(4)));\ntypedef int F25(int) __attribute__((vector_size(16)));\n', {'x86_64-linux-gnu': ('2:37', '2:37')}),
    ],
    'f': [
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, g };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nstatic v4si v = { 1, 2, 3, 4, g, g };\n', {'x86_64-linux-gnu': ('ok', '2:31')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, g };\n', {'x86_64-linux-gnu': ('2:10', '2:10')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, (int)&g };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, 5 };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4f v = { 1, 2, 3, 4, g };\n', {'x86_64-linux-gnu': ('ok', '2:23')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4f v = { 1, 2, 3, 4, 5 };\n', {'x86_64-linux-gnu': ('ok', '2:23')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, { g } };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nstruct S { v4si a; int b; } s = { { 1, 2, 3, 4, g }, 1 };\n', {'x86_64-linux-gnu': ('ok', '2:49')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nstruct S { v4si a; int b; } s = { { 1, 2, 3, 4 }, g };\n', {'x86_64-linux-gnu': ('2:51', '2:51')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si arr[2] = { { 1, 2, 3, 4, g }, { 5 } };\n', {'x86_64-linux-gnu': ('ok', '2:31')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si arr[2] = { 1, 2, 3, 4, 5, 6, 7, 8, g };\n', {'x86_64-linux-gnu': ('ok', '2:41')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { [4] = g };\n', {'x86_64-linux-gnu': ('2:6', '2:6')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, g, [0] = 1 };\n', {'x86_64-linux-gnu': ('2:6', '2:6')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = (v4si){ 1, 2, 3, 4, g };\n', {'x86_64-linux-gnu': ('ok', '2:30')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nvoid h(void) { static v4si v = { 1, 2, 3, 4, g }; (void)v; }\n', {'x86_64-linux-gnu': ('ok', '2:46')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nvoid h(void) { v4si v = { 1, 2, 3, 4, g }; (void)v; }\n', {'x86_64-linux-gnu': ('ok', '2:39')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, g++ };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, "x" };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, gp };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, 5.5 };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, 3, 4, (v4si){0} };\n', {'x86_64-linux-gnu': ('ok', '2:24')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nunion U { v4si a; int b; } u = { { 1, 2, 3, 4, g } };\n', {'x86_64-linux-gnu': ('ok', '2:48')}),
        ('typedef int v4si __attribute__((vector_size(16))); typedef float v4f __attribute__((ext_vector_type(4))); int g; int *gp;\nv4si v = { 1, 2, g, 4, g };\n', {'x86_64-linux-gnu': ('2:10', '2:24')}),
    ],

}


@pytest.mark.parametrize("group", sorted(CASES))
@pytest.mark.parametrize("target", ["x86_64-linux-gnu", "arm-linux-musleabi", "aarch64-linux-gnu"])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_clang_agreement(tmp_path, group, target, mode):
    cases = [(text, entry[target][0 if mode == "gnu" else 1]) for text, entry in CASES[group] if target in entry]
    if not cases:
        pytest.skip("not target dependent")
    got = first_errors(tmp_path, [c[0] for c in cases], mode, target)
    wrong = [(c[0], c[1], g) for c, g in zip(cases, got) if g != c[1]]
    assert not wrong, f"{len(wrong)} of {len(cases)} differ from Clang (source, Clang, Orion): {wrong[:3]}"
