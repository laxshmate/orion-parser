"""Regressions for the ninth independent audit of the C analysis, Maker V's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.10): the warnings a `#pragma clang diagnostic` can make errors (excess
initializers, many braces, -Wgnu-folding-constant in -Wpedantic, the library redeclaration and builtin-requires-header
warnings, -Wimplicit-int, -Wreturn-type through statement expressions), -Wpointer-sign for vectors and enums, and the
hard-float ARM profile (builtin:arm-hf).  Every expectation is the place Clang 18.1.8 reports (-std=c17; GNU mode
without, strict mode with -pedantic-errors)."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from orionparser.languages.c import targets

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
        out.append(None)
    except Exception as e:
        m = re.search(r":(\\d+):(\\d+): ", str(e))
        out.append(f"{m[1]}:{m[2]}" if m else "?" + str(e)[:80])
print(json.dumps(out))
"""
X86, ARM, ARMSOFT, A64 = "x86_64-linux-gnu", "arm-linux-gnueabihf", "arm-linux-musleabi", "aarch64-linux-gnu"


def first_errors(tmp_path, texts, mode, target=X86):
    """Orion's first error ("line:col") or None for each of ``texts`` (one fresh process: the builtin tables read
    ORION_CLANG_TARGET when the analysis starts)."""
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


def check(tmp_path, cases, target=X86):
    for mode, column in (("gnu", 1), ("strict", 2)):
        got = first_errors(tmp_path, [c[0] for c in cases], mode, target)
        wrong = [(c[0], c[column], g) for c, g in zip(cases, got) if g != c[column]]
        assert not wrong, f"{mode}: {len(wrong)} of {len(cases)} differ from Clang (source, Clang, Orion): {wrong[:3]}"


# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
P1_CASES = [
    ('#pragma clang diagnostic error "-Wexcess-initializers"\nint g;\nint a[1] = { 1, g };\n', '3:17', '3:17'),
    ('#pragma clang diagnostic error "-Wexcess-initializers"\nstruct P { int x; };\nstruct P p = {1,2};\n', '3:17', '3:17'),
    ('#pragma clang diagnostic error "-Wexcess-initializers"\nint a = {1,2};\n', '2:12', '2:12'),
    ('#pragma clang diagnostic error "-Wexcess-initializers"\ntypedef int v2si __attribute__((vector_size(8)));\nv2si v = {1,2,3};\n', '3:15', '3:15'),
    ('#pragma clang diagnostic error "-Wexcess-initializers"\nint f(void) { return ((union{int a; short s;}){1,2}).a; }\n', '2:50', '2:50'),
    ('int a[1] = {1,2};\n', None, '1:15'),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nint a[1] = {1,2};\n', None, None),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nstruct P { int x; };\nstruct P p = {1,2};\n', None, None),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nint a = {1,2};\n', None, None),
    ('#pragma clang diagnostic error "-Wmany-braces-around-scalar-init"\nint a = {{1}};\n', '2:10', '2:10'),
    ('int a = {{1}};\n', None, '1:10'),
    ('#pragma clang diagnostic ignored "-Wmany-braces-around-scalar-init"\nint a = {{1}};\n', None, None),
    ('#pragma clang diagnostic error "-Wmany-braces-around-scalar-init"\nint a = {{1}, 2};\n', '2:10', '2:10'),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nint a[2][1] = {{1,2},{3}};\n', None, None),
    ('#pragma clang diagnostic error "-Wexcess-initializers"\nchar s[2] = "abc";\n', '2:13', '2:13'),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nchar s[2] = "abc";\n', None, None),
    ('#pragma clang diagnostic ignored "-Wexcess-initializers"\nstruct P { int x; };\nint f(void){ struct P p = {1,2,3}; return p.x; }\n', None, None),
    ('#pragma clang diagnostic error "-Wpedantic"\nint a[1] = {1,2};\n', None, '2:15'),
    ('#pragma clang diagnostic error "-Wall"\nint a[1] = {1,2};\n', None, '2:15'),
    ('#pragma clang diagnostic ignored "-Weverything"\nint a[1] = {1,2};\n', None, None),
    ('int a[1] = {1,2};\nint b = {{1}};\n', None, '1:15'),
    ('#pragma clang diagnostic push\n#pragma clang diagnostic ignored "-Wexcess-initializers"\nint a[1] = {1,2};\n#pragma clang diagnostic pop\nint b[1] = {1,2};\n', None, '5:15'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
P2_CASES = [
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 7; int a[k]; int b = sizeof(a);\n', '2:22', '2:22'),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 7; int a[k]; int b = sizeof(a);\n', None, '2:22'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 7; int a[k]; int b = sizeof(a);\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 7; int a[k]; int b = sizeof(a);\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 7; struct B { char a : k; };\n', '2:38', '2:38'),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 7; struct B { char a : k; };\n', '2:38', '2:38'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 7; struct B { char a : k; };\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 7; struct B { char a : k; };\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nvoid f(void) { struct B { char a : ({ 7; }); }; }\n', '2:36', '2:37'),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid f(void) { struct B { char a : ({ 7; }); }; }\n', '2:37', '2:37'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nvoid f(void) { struct B { char a : ({ 7; }); }; }\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nvoid f(void) { struct B { char a : ({ 7; }); }; }\n', None, '2:37'),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 7; int f(int x){ switch(x){ case k: return 1; } return 0; }\n', '2:48', '2:48'),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 7; int f(int x){ switch(x){ case k: return 1; } return 0; }\n', '2:48', '2:48'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 7; int f(int x){ switch(x){ case k: return 1; } return 0; }\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 7; int f(int x){ switch(x){ case k: return 1; } return 0; }\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 7; enum { E = k };\n', '2:29', '2:29'),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 7; enum { E = k };\n', '2:29', '2:29'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 7; enum { E = k };\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 7; enum { E = k };\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 7; _Static_assert(k == 7, "");\n', '2:33', '2:33'),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 7; _Static_assert(k == 7, "");\n', '2:33', '2:33'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 7; _Static_assert(k == 7, "");\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 7; _Static_assert(k == 7, "");\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nint g; _Static_assert((long)&g, "");\n', '2:23', '2:23'),
    ('#pragma clang diagnostic error "-Wpedantic"\nint g; _Static_assert((long)&g, "");\n', '2:23', '2:23'),
    ('#pragma clang diagnostic ignored "-Wgnu"\nint g; _Static_assert((long)&g, "");\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nint g; _Static_assert((long)&g, "");\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nvoid f(void){ int a[(0,3)]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic error "-Wpedantic"\nvoid f(void){ int a[(0,3)]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic ignored "-Wgnu"\nvoid f(void){ int a[(0,3)]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nvoid f(void){ int a[(0,3)]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic error "-Wgnu-folding-constant"\nconst int k = 3; void f(void){ int a[k]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic error "-Wpedantic"\nconst int k = 3; void f(void){ int a[k]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic ignored "-Wgnu"\nconst int k = 3; void f(void){ int a[k]; (void)a; }\n', None, None),
    ('#pragma clang diagnostic warning "-Wgnu-folding-constant"\nconst int k = 3; void f(void){ int a[k]; (void)a; }\n', None, None),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
P4_CASES = [
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nvoid abort(void);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\ndouble abs(double);\n', '2:8', '2:8'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint abs(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint abs(void);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint __builtin_printf(int);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint exit(int);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wall"\nint fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint fopen(const char *a, const char *b){ return 0; }\n', '2:5', '2:5'),
    ('int fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\ntypedef struct _IO_FILE FILE;\nint fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\ntypedef struct _IO_FILE FILE;\nFILE *fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\ntypedef struct _IO_FILE FILE;\nint fopen(const char *, const char *);\n', '3:5', '3:5'),
    ('#pragma clang diagnostic ignored "-Wbuiltin-requires-header"\nint fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint fopen(const char *, const char *);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nvoid f(void){ int fopen(const char *, const char *); }\n', '2:19', '2:19'),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nstatic int fopen(const char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint fprintf(int, const char *, ...);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint fscanf(int, const char *, ...);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint getcontext(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nvoid *malloc(int);\n', '2:7', '2:7'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nvoid *malloc(unsigned long);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nvoid memcpy(void *, const void *, unsigned long);\n', '2:6', '2:6'),
    ('#pragma clang diagnostic error "-Wall"\nint printf(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf(int a){ return a; }\n', '2:5', '2:5'),
    ('int printf(int);\n', None, None),
    ('#pragma clang diagnostic error "-Weverything"\nint printf(int);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic ignored "-Wincompatible-library-redeclaration"\nint printf(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf(int);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nvoid f(void){ int printf(int); }\n', '2:19', '2:19'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf();\n', '2:5', '2:11'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf(const char *, ...);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf(int);\nint printf(const char *, ...);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf(int);\nint printf(int);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint printf;\n', '2:5', '2:5'),
    ('#pragma clang diagnostic warning "-Wincompatible-library-redeclaration"\nint printf(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\ntypedef int jmp_buf[4];\nint setjmp(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint setjmp(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint sigsetjmp(int, int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nfloat sin(float);\n', '2:7', '2:7'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\ndouble sin(double);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nstatic int printf(int);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nchar *strcpy(char *, char *);\n', '2:7', '2:7'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nchar *strcpy(char *, const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nint strlen(const char *);\n', '2:5', '2:5'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nlong strlen(int);\n', '2:6', '2:6'),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nunsigned long strlen(const char *);\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-library-redeclaration"\nunsigned long strlen(char *);\n', '2:15', '2:15'),
    ('#pragma clang diagnostic error "-Wbuiltin-requires-header"\nint vfprintf(int, const char *, int);\n', '2:5', '2:5'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
P5_CASES = [
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p && ({ return 1; 0; }); }\n', '2:41', '2:22'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nvoid exit(int); int f(int p) { p && ({ exit(1); 0; }); }\n', '2:56', '2:38'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p, int q) { p && q && ({ return 1; 0; }); }\n', '2:53', '2:34'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nvoid g(int); int f(int p) { g(p ? ({ return 1; 0; }) : 0); }\n', '2:60', '2:36'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { (p, ({ return 1; 0; })); }\n', None, '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ? ({ return 1; 0; }) : 0; }\n', '2:44', '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ? 0 : ({ return 1; 0; }); }\n', '2:44', '2:25'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ? ({ return 1; 0; }) : ({ return 2; 0; }); }\n', None, '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { return p ? ({ return 1; 0; }) : ({ return 2; 0; }); }\n', None, '2:28'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ?: ({ return 1; 0; }); }\n', '2:41', '2:19'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nvoid exit(int); int f(int p) { p ? ({ exit(1); 0; }) : 0; }\n', '2:59', '2:37'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ? ({ goto out; 0; }) : 0; out: ; }\n', '2:51', '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p, int q) { p ? q ? ({ return 1; 0; }) : 0 : 0; }\n', '2:59', '2:32'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { return p ? ({ 1; }) : 0; }\n', None, '2:28'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p ? ({ return 1; 0; }) : 0; return 5; }\n', None, '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { int x = p ? ({ return 1; 0; }) : 0; (void)x; }\n', '2:61', '2:29'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { do { p++; } while (p ? ({ return 1; 0; }) : 0); }\n', '2:64', '2:40'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { for (;({ if (p) return 1; 0; });) ; }\n', '2:52', '2:23'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { if (({ if (p) return 1; 0; })) return 3; }\n', '2:57', '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { if (({ p; })) return 3; }\n', '2:40', '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { if (({ p; })) return 3; else return 4; }\n', None, '2:21'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { p || ({ return 1; 0; }); }\n', '2:41', '2:22'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { ({ return 1; 0; }); }\n', None, '2:17'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { ({ return 1; 0; }); return 2; }\n', None, '2:17'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { switch (({ if (p) return 1; 0; })) { case 0: break; } }\n', '2:70', '2:25'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { return (p ? ({ 1; }) : ({ return 2; 3; })); }\n', None, '2:29'),
    ('#pragma clang diagnostic error "-Wreturn-type"\nint f(int p) { while (({ if (p) return 1; 1; })) ; }\n', '2:52', '2:24'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
S1_CASES = [
    ('_Bool a; unsigned char *p = &a;\n', None, '1:25'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\n_Bool a; unsigned char *p = &a;\n', None, None),
    ('signed char a; char *p = &a;\n', None, '1:22'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nsigned char a; char *p = &a;\n', None, '2:22'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nchar a; unsigned char *p = &a;\n', '2:24', '2:24'),
    ('enum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nenum E { A }; enum E a; int *p = &a;\n', None, '2:30'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nfloat a; int *p = &a;\n', None, '2:15'),
    ('int a; unsigned *p = &a;\n', None, '1:18'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\n__int128 a; unsigned __int128 *p = &a;\n', '2:32', '2:32'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nint a; unsigned *p = &a;\n', None, '2:18'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nint a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nint a; long *p = &a;\n', None, '2:14'),
    ('long a; unsigned long *p = &a;\n', None, '1:24'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nlong a; unsigned long *p = &a;\n', None, '2:24'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nint a; unsigned long *p = &a;\n', '2:23', '2:23'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nint a; unsigned long *p = &a;\n', None, '2:23'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nshort a; unsigned short *p = &a;\n', '2:26', '2:26'),
    ('typedef int wchar_t; wchar_t a; unsigned *p = &a;\n', None, '1:43'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int wchar_t; wchar_t a; unsigned *p = &a;\n', None, '2:43'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nvoid g(v4u *); v4 a; void f(void){ g(&a); }\n', None, '3:38'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nvoid g(v4u *); v4 a; void f(void){ g(&a); }\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; void f(void){ v4u *p; p = &a; }\n', '3:31', '3:31'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', '3:14', '3:14'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '2:15'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '3:15'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ntypedef long long l2 __attribute__((vector_size(16)));\nv4 a; l2 *p = &a;\n', '4:11', '4:11'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ntypedef long long l2 __attribute__((vector_size(16)));\nv4 a; l2 *p = &a;\n', None, '4:11'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '3:12'),
    ('typedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ntypedef float f4 __attribute__((vector_size(16)));\nv4 a; f4 *p = &a;\n', '4:11', '4:11'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ntypedef float f4 __attribute__((vector_size(16)));\nv4 a; f4 *p = &a;\n', None, '4:11'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef long l2 __attribute__((vector_size(16))); typedef unsigned long ul2 __attribute__((vector_size(16)));\nl2 a; ul2 *p = &a;\n', '3:12', '3:12'),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 *a; v4u **p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 *a; v4u **p = &a;\n', None, None),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; const v4u *p = &a;\n', None, '2:18'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; const v4u *p = &a;\n', None, '3:18'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nconst v4 a; v4u *p = &a;\n', None, '3:18'),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *f(void){ return &a; }\n', None, '2:28'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *f(void){ return &a; }\n', None, '3:28'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4 *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef short s8 __attribute__((vector_size(16))); typedef unsigned short us8 __attribute__((vector_size(16)));\ns8 a; us8 *p = &a;\n', '3:12', '3:12'),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ntypedef int v2 __attribute__((vector_size(8)));\nv4 a; v2 *p = &a;\n', None, '4:11'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
II_CASES = [
    ('f(void){ return 0; }\n', '1:1', '1:1'),
    ('f(){ return 0; }\n', '1:1', '1:1'),
    ('const x = 1;\n', '1:7', '1:7'),
    ('static y;\n', '1:8', '1:8'),
    ('int g(a) { return a; }\n', '1:7', '1:7'),
    ('int g(a, b) int a; { return a; }\n', '1:10', '1:10'),
    ('f(int x){ return x; }\n', '1:1', '1:1'),
    ('int h(void); k(void);\n', '1:14', '1:14'),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nf(void){ return 0; }\n', None, None),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nf(){ return 0; }\n', None, '2:2'),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nconst x = 1;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nint g(a) { return a; }\n', None, None),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nstatic y;\n', None, None),
    ('#pragma clang diagnostic warning "-Wimplicit-int"\nconst x = 1;\n', '2:7', '2:7'),
    ('#pragma clang diagnostic ignored "-Wall"\nconst x = 1;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpedantic"\nconst x = 1;\n', '2:7', '2:7'),
    ('#pragma clang diagnostic ignored "-Wimplicit"\nconst x = 1;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wimplicit"\nf(){ return 0; }\n', None, '2:2'),
    ('#pragma clang diagnostic ignored "-Wimplicit-int"\nint g(a, b) { return a; }\n', None, None),
    ('int h(void) { return sizeof(int); }\nf(void);\n', '2:1', '2:1'),
    ('#pragma clang diagnostic push\n#pragma clang diagnostic ignored "-Wimplicit-int"\nconst x = 1;\n#pragma clang diagnostic pop\nconst y = 2;\n', '5:7', '5:7'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
X_CASES = [
    ('#pragma clang diagnostic ignored "-Wgnu"\nstruct { int a; };\n', None, '2:1'),
    ('int;\n', None, '1:1'),
    ('#pragma clang diagnostic ignored "-Wmissing-declarations"\nint;\n', None, None),
    ('#pragma clang diagnostic error "-Wmissing-declarations"\nint;\n', '2:1', '2:1'),
    ('void f(void){ _Complex double c; c++; }\n', None, '1:35'),
    ('void f(void){ _Complex int c; c++; }\n', None, '1:24'),
    ('#pragma clang diagnostic ignored "-Wgnu-complex-integer"\nvoid f(void){ _Complex double c; c++; }\n', None, '2:35'),
    ('int a = __builtin_offsetof(struct S { int a; }, a);\n', None, '1:35'),
    ('int a = __builtin_offsetof(struct { int a; }, a);\n', None, '1:28'),
    ('int a = __builtin_offsetof(union U { int a; }, a);\n', None, '1:34'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
S1_ARM_CASES = [
    ('enum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('enum E { A }; enum E a; int *p = &a;\n', None, '1:30'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nenum E { A }; enum E a; int *p = &a;\n', '2:30', '2:30'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nenum E { A }; enum E a; int *p = &a;\n', None, '2:30'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nenum E { A }; enum E a; int *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nenum E { A }; enum E a; int *p = &a;\n', None, '2:30'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '2:14'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '3:14'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '2:15'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '3:15'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', '3:15', '3:15'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '3:15'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, None),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '3:14'),
    ('typedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '3:12'),
    ('typedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, None),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '2:12'),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, None),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
S1_A64_CASES = [
    ('enum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('enum E { A }; enum E a; int *p = &a;\n', None, '1:30'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nenum E { A }; enum E a; int *p = &a;\n', '2:30', '2:30'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nenum E { A }; enum E a; int *p = &a;\n', None, '2:30'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nenum E { A }; enum E a; int *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nenum E { A }; enum E a; int *p = &a;\n', None, '2:30'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wpointer-sign"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\nenum E { A }; enum E a; unsigned *p = &a;\n', None, None),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '2:14'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; sc16 *p = &a;\n', None, '3:14'),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '2:15'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '3:15'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', '3:15', '3:15'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, '3:15'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nsc16 a; uc16 *p = &a;\n', None, None),
    ('typedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '2:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nuc16 a; c16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', '3:14', '3:14'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '3:14'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef char c16 __attribute__((vector_size(16))); typedef signed char sc16 __attribute__((vector_size(16))); typedef unsigned char uc16 __attribute__((vector_size(16)));\nc16 a; uc16 *p = &a;\n', None, '3:14'),
    ('typedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, None),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef unsigned e4u __attribute__((ext_vector_type(4)));\ne4 a; e4u *p = &a;\n', None, '3:12'),
    ('typedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int e4 __attribute__((ext_vector_type(4)));typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\ne4 a; v4u *p = &a;\n', None, None),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '2:12'),
    ('typedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '2:12'),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4u a; v4 *p = &a;\n', None, None),
    ('#pragma clang diagnostic error "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic error "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', '3:12', '3:12'),
    ('#pragma clang diagnostic ignored "-Wincompatible-pointer-types"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, '3:12'),
    ('#pragma clang diagnostic ignored "-Wpointer-sign"\ntypedef int v4 __attribute__((vector_size(16))); typedef unsigned v4u __attribute__((vector_size(16)));\nv4 a; v4u *p = &a;\n', None, None),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
S2_HARD_CASES = [
    ('int a = sizeof(__bf16);\n', None, None),
    ('__bf16 x;\n', None, None),
    ('void f(__bf16 x){}\n', None, None),
    ('#ifdef __ARM_PCS_VFP\nint vfp;\n#else\nint soft = 1 / 0;\n#endif\n', None, None),
    ('#ifdef __SOFTFP__\nint soft = 1 / 0;\n#endif\nint ok;\n', None, None),
    ('_Static_assert(__atomic_always_lock_free(4,0),"");\n', None, None),
    ('_Static_assert(__atomic_always_lock_free(8,0),"");\n', None, None),
    ('_Static_assert(__ARM_ARCH>=6,"");\n', None, None),
    ('struct S { __bf16 a; }; int n = sizeof(struct S);\n', None, None),
    ('__bf16 f(__bf16 a){ return a; }\n', None, None),
    ('_Static_assert(sizeof(long double)==8,"");\n', None, None),
    ('__fp16 h; _Float16 g;\n', None, None),
    ('#ifdef __VFP_FP__\nint v;\n#else\nint s = 1/0;\n#endif\n', None, None),
    ('#if __ARM_FP\nint v;\n#else\nint s = 1/0;\n#endif\n', None, None),
    ('int x; void f(void){ (void)__builtin_arm_ldrex(&x); }\n', None, None),
    ('_Static_assert(__GCC_ATOMIC_INT_LOCK_FREE==2,"");\n', None, None),
    ('_Atomic int ai; int f(void){ return ai; }\n', None, None),
    ('_Static_assert(__ARM_FEATURE_LDREX,"");\n', None, None),
    ('#if defined(__ARM_ARCH_6KZ__)\nint v;\n#else\nint s = 1/0;\n#endif\n', None, None),
    ('#ifdef __THUMB_INTERWORK__\nint s = 1/0;\n#endif\nint ok;\n', '2:10', '2:10'),
]

# (source, first error in GNU mode, first error in strict mode): line:col as Clang 18.1.8 reports it
S2_SOFT_CASES = [
    ('int a = sizeof(__bf16);\n', '1:16', '1:16'),
    ('__bf16 x;\n', '1:1', '1:1'),
    ('void f(__bf16 x){}\n', '1:8', '1:8'),
    ('#ifdef __ARM_PCS_VFP\nint vfp;\n#else\nint soft = 1 / 0;\n#endif\n', '4:14', '4:14'),
    ('#ifdef __SOFTFP__\nint soft = 1 / 0;\n#endif\nint ok;\n', '2:14', '2:14'),
    ('_Static_assert(__atomic_always_lock_free(4,0),"");\n', '1:16', '1:16'),
    ('_Static_assert(__atomic_always_lock_free(8,0),"");\n', '1:16', '1:16'),
    ('_Static_assert(__ARM_ARCH>=6,"");\n', '1:16', '1:16'),
    ('struct S { __bf16 a; }; int n = sizeof(struct S);\n', '1:12', '1:12'),
    ('__bf16 f(__bf16 a){ return a; }\n', '1:10', '1:10'),
    ('_Static_assert(sizeof(long double)==8,"");\n', None, None),
    ('__fp16 h; _Float16 g;\n', None, None),
    ('#ifdef __VFP_FP__\nint v;\n#else\nint s = 1/0;\n#endif\n', None, None),
    ('#if __ARM_FP\nint v;\n#else\nint s = 1/0;\n#endif\n', '4:10', '4:10'),
    ('int x; void f(void){ (void)__builtin_arm_ldrex(&x); }\n', None, None),
    ('_Static_assert(__GCC_ATOMIC_INT_LOCK_FREE==2,"");\n', '1:16', '1:16'),
    ('_Atomic int ai; int f(void){ return ai; }\n', None, None),
    ('_Static_assert(__ARM_FEATURE_LDREX,"");\n', '1:16', '1:16'),
    ('#if defined(__ARM_ARCH_6KZ__)\nint v;\n#else\nint s = 1/0;\n#endif\n', '4:10', '4:10'),
    ('#ifdef __THUMB_INTERWORK__\nint s = 1/0;\n#endif\nint ok;\n', None, None),
]


def test_p1_excess_initializers_and_many_braces_follow_the_pragma(tmp_path):
    check(tmp_path, P1_CASES)


def test_p2_gnu_folding_constant_is_in_pedantic_but_the_vla_one_is_not(tmp_path):
    check(tmp_path, P2_CASES)


def test_p4_library_redeclaration_and_builtin_requires_header_warnings(tmp_path):
    check(tmp_path, P4_CASES)


def test_p5_return_type_through_statement_expressions_in_branches(tmp_path):
    check(tmp_path, P5_CASES)


def test_s1_pointer_sign_for_vectors_and_enums(tmp_path):
    check(tmp_path, S1_CASES)
    check(tmp_path, S1_ARM_CASES, ARM)
    check(tmp_path, S1_A64_CASES, A64)


def test_implicit_int_pragma(tmp_path):
    check(tmp_path, II_CASES)


def test_missing_declarations_and_offsetof_places(tmp_path):
    check(tmp_path, X_CASES)


def test_s2_hard_float_arm_triple_follows_its_float_abi(tmp_path):
    check(tmp_path, S2_HARD_CASES, ARM)
    check(tmp_path, S2_SOFT_CASES, ARMSOFT)


@pytest.mark.parametrize("triple, expected", [("arm-linux-gnueabihf", "arm-hf"), ("arm-linux-musleabihf", "arm-hf"),
                                              ("armv7-linux-gnueabihf", "arm-hf"), ("arm-linux-musleabi", "arm"),
                                              ("arm-linux-gnueabi", "arm"), ("aarch64-linux-gnu", "aarch64"),
                                              ("x86_64-linux-gnu", "x86_64")])
def test_builtin_profile_of_a_triple(triple, expected):
    assert targets.builtin_name_for(triple) == expected


def test_hard_float_triples():
    assert targets.hard_float("arm-linux-gnueabihf") is True
    assert targets.hard_float("arm-linux-musleabi") is False
    assert targets.hard_float("x86_64-linux-gnu") is None
    assert targets.hard_float(None) is None


def test_the_hard_float_profile_has_the_hard_float_macros():
    soft = targets.load_profile(targets.builtin_target("builtin:arm"))
    hard = targets.load_profile(targets.builtin_target("builtin:arm-hf"))
    assert targets.profile_hard_float(soft) is False and targets.profile_hard_float(hard) is True
    assert hard.clang_target == "arm-linux-gnueabihf" and targets.profile_arch(hard) == "arm"
    assert hard.sysroot and os.path.isdir(os.path.join(hard.sysroot, "usr", "include"))


def test_a_float_abi_mismatch_of_a_named_profile_is_an_error(monkeypatch, tmp_path):
    monkeypatch.delenv("ORION_C_TARGET", raising=False)
    monkeypatch.setenv("ORION_TARGETS_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-gnueabihf")
    assert targets.find_target()[0].name == "arm-hf"
    assert targets.find_target("builtin:arm-hf")[0].name == "arm-hf"
    with pytest.raises(targets.TargetMismatch, match="soft-float ARM profile"):
        targets.find_target("builtin:arm")
    monkeypatch.setenv("ORION_CLANG_TARGET", "arm-linux-musleabi")
    assert targets.find_target()[0].name == "arm"
    with pytest.raises(targets.TargetMismatch, match="hard-float ARM profile"):
        targets.find_target("builtin:arm-hf")


@pytest.mark.parametrize("message, flag, groups", [
    ("excess elements in array initializer", "excess-initializers", ()),
    ("excess elements in vector initializer", "excess-initializers", ()),
    ("too many braces around scalar initializer", "many-braces-around-scalar-init", ()),
    ("expression is not an integer constant expression; folding it to a constant is a GNU extension",
     "gnu-folding-constant", ("pedantic", "gnu")),
    ("variable length array folded to constant array as an extension", "gnu-folding-constant:vla", ("gnu",)),
    ("incompatible redeclaration of library function 'printf'", "incompatible-library-redeclaration", ()),
    ("declaration of built-in function 'fopen' requires inclusion of the header <stdio.h>", "builtin-requires-header", ()),
    ("ISO C does not support '++'/'--' on complex integer type '_Complex double'", "", ("pedantic",)),
    ("type specifier missing, defaults to 'int'; ISO C99 and later do not support implicit int", "implicit-int",
     ("implicit", "all")),
])
def test_diagnostic_groups(message, flag, groups):
    from orionparser.graph.c_diag_pragmas import classify, _targets
    assert classify(message, "ext")[0] == flag
    names = _targets(flag)
    assert flag.split(":")[0] in names and all(g in names for g in groups)
    assert ("pedantic" in names) == ("pedantic" in groups) and ("gnu" in names) == ("gnu" in groups)
