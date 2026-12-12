"""Regressions for the ninth independent audit of the C analysis, Maker Q's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.6): builtins that may be defined (the attribute `i`: `__clear_cache`, Q1),
the type of every builtin's implicit declaration for a redeclaration (Q2), the constant initializers of objects of
static storage (Q3) and the excess elements of an initializer (Q4).  Every expectation is the place Clang 18.1.8
reports (-std=c17 -nostdinc; GNU mode -fgnu-keywords, strict mode -pedantic-errors), on x86-64, ARM and AArch64."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = str(ROOT / "src")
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
X86, ARM, A64 = "x86_64-linux-gnu", "arm-linux-gnueabihf", "aarch64-linux-gnu"


def first_errors(tmp_path, texts, mode, target=X86):
    """Orion's first error ("line:col") or None for each of ``texts`` (one fresh process: the builtin tables read
    ORION_CLANG_TARGET when the analysis starts)."""
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{target[:3]}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{target[:3]}_{len(texts)}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def check(tmp_path, cases, mode, target, prefix=""):
    """``cases``: (text, expected) with expected (gnu, strict) or {target: (gnu, strict)}."""
    texts, wanted = [], []
    for text, expected in cases:
        if isinstance(expected, dict):
            expected = expected[target]
        texts.append(prefix + text)
        wanted.append(expected[0 if mode == "gnu" else 1])
    got = first_errors(tmp_path, texts, mode, target)
    bad = [(t, w, g) for t, w, g in zip(texts, wanted, got) if w != g]
    assert not bad, bad


# Q1 / Q2: (target, source, first error GNU, first error strict)
BUILTIN_DECLS = [
    (X86, 'void __builtin___vprintf_chk(void);\n', '1:6', '1:6'),
    (X86, 'int __builtin_acosf128(int);\n', '1:5', '1:5'),
    (X86, 'double __builtin_acosf128(double x) { return x; }\n', '1:8', '1:8'),
    (X86, '__float128 __builtin_acosf128(__float128 x) { return x; }\n', '1:12', '1:12'),
    (X86, '__float128 __builtin_acosf128(__float128);\n', None, None),
    (X86, 'typedef float v4sf __attribute__((vector_size(16)));\ntypedef short v8hi __attribute__((vector_size(16)));\nv4sf __builtin_ia32_vcvtph2ps(v8hi);\n', None, None),
    (X86, 'int __builtin_ia32_vcvtph2ps(int);\n', '1:5', '1:5'),
    (X86, 'void __builtin_ia32_vcvtph2ps(void) { }\n', '1:6', '1:6'),
    (X86, 'void _mm_clflush(void);\n', '1:6', '1:6'),
    (X86, 'void _mm_clflush(const void *p) { }\n', '1:6', '1:6'),
    (X86, 'void _mm_clflush(const void *);\nunsigned int _mm_getcsr(void);\n', None, None),
    (X86, 'void f(char *p) { _mm_prefetch(p, 0); }\n', None, None),
    (X86, 'typedef struct F FILE;\nint __builtin_fprintf(int);\n', '2:5', '2:5'),
    (X86, 'int __builtin_fprintf(int);\n', None, None),
    (X86, 'typedef struct F FILE;\nint __builtin_fprintf(FILE *, const char *, ...);\n', None, None),
    (X86, 'struct FILE;\nint __builtin_fscanf(int);\n', '2:5', '2:5'),
    (X86, 'int __builtin_vprintf(const char *, __builtin_va_list);\n', None, None),
    (X86, 'int __builtin_vprintf(const char *, int);\n', '1:5', '1:5'),
    (X86, 'int f(void){ return __rdtsc(); }\nunsigned long long __rdtsc(void) { return 1; }\n', '2:20', '2:20'),
    (X86, 'void __builtin_ia32_pause(int);\n', '1:6', '1:6'),
    (X86, 'void *__builtin_assume_aligned(const void *, unsigned long, ...);\nint __builtin_isinf_sign();\n', '2:5', '2:25'),
    (X86, 'int __builtin_assume_aligned(int);\n', '1:5', '1:5'),
    (ARM, 'void __clear_cache(void *a, void *b) { }\n', None, None),
    (ARM, 'void __clear_cache(void);\n', '1:6', '1:6'),
    (ARM, 'void __clear_cache(char *a, char *b) { }\n', '1:6', '1:6'),
    (ARM, 'void __clear_cache(void *, void *);\nvoid __clear_cache(void *a, void *b) { }\n', None, None),
    (ARM, 'void __builtin_neon_vaddq_v(void);\n', '1:6', '1:6'),
    (ARM, 'typedef signed char v16 __attribute__((vector_size(16)));\nv16 __builtin_neon_vaddq_v(v16, v16, int);\n', None, None),
    (ARM, 'int __builtin_arm_ldrex(int);\n', '1:5', '1:5'),
    (A64, 'void __clear_cache(void *a, void *b) { }\n', None, None),
    (A64, 'int __clear_cache(void *a, void *b);\n', '1:5', '1:5'),
    (A64, 'void __builtin_neon_vaddq_v(void);\n', '1:6', '1:6'),
    (A64, '__SVInt8_t __builtin_sve_svabs_s8_z(__SVBool_t, __SVInt8_t);\n', None, None),
    (A64, 'int __builtin_sve_svabs_s8_z(int, int);\n', '1:5', '1:5'),
    (A64, '__SVInt8_t __builtin_sve_svabs_s8_z(__SVBool_t, int);\n', '1:12', '1:12'),
    (A64, 'void __builtin_sve_svget_neonq_u16(void);\n', '1:6', '1:6'),
    (A64, '__clang_svuint8x2_t __builtin_sve_svld1_u8_x2(__SVCount_t, const unsigned char *);\n', None, None),
    (A64, '__clang_svuint8x2_t __builtin_sve_svld1_u8_x2(__SVCount_t, const signed char *);\n', '1:21', '1:21'),
    (A64, 'long __builtin_sme_svread_hor_za8_s8_vg2(unsigned long, unsigned int);\n', '1:6', '1:6'),
]


# Q3: a static object's initializer (after STATIC_HEAD; lines are counted with it)
STATIC_HEAD = ("typedef __UINTPTR_TYPE__ uintptr_t;\n"
               "int g; int arr[4]; struct S { int a; int b; } s; void fn(void);\n")
STATIC_CASES = [
    ('_Bool v = (_Bool)&g;\n', (None, None)),  # q01.c
    ('char v = (_Bool)&g;\n', (None, None)),  # q02.c
    ('int v = (int)(long)&((struct S*)0)->b;\n', (None, None)),  # q03.c
    ('float v = (float)(long)&g;\n', ('3:11', '3:11')),  # q04.c
    ('long v = (long)&g & 0;\n', ('3:19', '3:19')),  # q05.c
    ('long v = (long)&g * 2;\n', ('3:19', '3:19')),  # q06.c
    ('long v = -(long)&g;\n', ('3:10', '3:10')),  # q07.c
    ('long v = (long)&g >> 1;\n', ('3:19', '3:19')),  # q08.c
    ('double v = (double)(uintptr_t)&g;\n', ('3:12', '3:12')),  # q09.c
    ('long v = (long)&arr[2] - (long)&arr[0];\n', ('3:24', '3:24')),  # q10.c
    ('long v = (long)&g + 4;\n', (None, None)),  # q11.c
    ('long v = 4 + (long)&g;\n', (None, None)),  # q12.c
    ('long v = (long)&g - 4;\n', (None, None)),  # q13.c
    ('long v = 4 - (long)&g;\n', ('3:12', '3:12')),  # q14.c
    ('int v = (long)&g;\n', {X86: ('3:9', '3:9'), ARM: (None, None), A64: ('3:9', '3:9')}),  # q15.c
    ('long long v = (long long)&g;\n', {X86: (None, None), ARM: ('3:15', '3:15'), A64: (None, None)}),  # q16.c
    ('unsigned long v = (unsigned long)(long)&g;\n', (None, None)),  # q17.c
    ('short v = (short)(long)&g;\n', ('3:11', '3:11')),  # q18.c
    ('long v = !(long)&g;\n', (None, None)),  # q19.c
    ('long v = (long)&g == 0;\n', ('3:10', '3:10')),  # q20.c
    ('long v = (long)&g ? 1 : 2;\n', (None, None)),  # q21.c
    ('void *v = (void*)(long)&g;\n', (None, None)),  # q22.c
    ('char *v = (char*)(long)&g + 1;\n', (None, None)),  # q23.c
    ('long v = (long)(char*)0 + 4;\n', (None, None)),  # q24.c
    ('long v = (long)&((struct S*)0)->b * 2;\n', (None, None)),  # q25.c
    ('float v = (float)(long)&((struct S*)0)->b;\n', (None, None)),  # q26.c
    ('_Bool v = &g;\n', (None, None)),  # q27.c
    ('long v = (long)&g | 0;\n', ('3:19', '3:19')),  # q28.c
    ('long v = ~(long)&g;\n', ('3:10', '3:10')),  # q29.c
    ('long v = (long)&g % 2;\n', ('3:19', '3:19')),  # q30.c
    ('int v[2] = { (int)(long)&g, 1 };\n', {X86: ('3:14', '3:14'), ARM: (None, None), A64: ('3:14', '3:14')}),  # q31.c
    ('struct T { long x; float y; } v = { (long)&g, (float)(long)&g };\n', ('3:47', '3:47')),  # q32.c
    ('long v = (long)"abc";\n', (None, None)),  # q33.c
    ('long v = (long)arr;\n', (None, None)),  # q34.c
    ('long v = (long)fn;\n', (None, None)),  # q35.c
    ('long v = (long)&g && 1;\n', (None, None)),  # q36.c
    ('long v = +(long)&g;\n', (None, None)),  # q37.c
    ('long v = (long)(int*)8;\n', (None, None)),  # q38.c
    ('int v = (int)(int*)8;\n', (None, None)),  # q39.c
    ('long v = (long)&g - (long)&g;\n', ('3:19', '3:19')),  # q40.c
    ('long v = (long)(&g + 1);\n', (None, None)),  # q41.c
    ('void f(void) { static long v = (long)&g & 1; }\n', ('3:41', '3:41')),  # q42.c
    ('long v = (long)&g / 1;\n', ('3:19', '3:19')),  # q43.c
    ('long v = (unsigned char)(long)&g;\n', ('3:10', '3:10')),  # q44.c
    ('double v = (long)&g;\n', ('3:12', '3:12')),  # q45.c
    ('_Bool v = (long)&g;\n', (None, None)),  # q46.c
    ('long v = (long)&g < 1;\n', ('3:10', '3:10')),  # q47.c
    ('long v = (_Bool)(long)&g + 1;\n', (None, None)),  # q48.c
    ('long v = (long)(_Bool)&g * 3;\n', (None, None)),  # q49.c
    ('long v = (long)&s.b + 1;\n', (None, None)),  # q50.c
    ('int v = (int)&g;\n', {X86: ('3:9', '3:9'), ARM: (None, None), A64: ('3:9', '3:9')}),  # q51.c
    ('long v = (long)&g + (long)&g;\n', ('3:19', '3:19')),  # q52.c
    ('float v = (float)(_Bool)&g;\n', (None, None)),  # q53.c
    ('long v = 1 ? (long)&g : 0;\n', (None, None)),  # q54.c
    ('long v = (long)((char*)&g - (char*)&g);\n', (None, None)),  # q55.c
    ('long v = (long)(&arr[2] - &arr[0]);\n', (None, None)),  # q56.c
    ('int v = (long)&g & 0;\n', ('3:9', '3:9')),  # q57.c
    ('long v = (long)((long)&g & 0);\n', ('3:26', '3:26')),  # q58.c
    ('long v[2] = { 1, (long)&g == 0 };\n', ('3:18', '3:18')),  # q59.c
    ('long v = ((long)&g & 0);\n', ('3:20', '3:20')),  # q60.c
    ('double v = (long)&g & 0;\n', ('3:12', '3:12')),  # q61.c
    ('unsigned long v = (long)&g;\n', (None, None)),  # q62.c
    ('char *v = (char*)((long)&g * 2);\n', ('3:11', '3:11')),  # q63.c
    ('long v = (long)&g + 1 - 1;\n', (None, None)),  # q64.c
    ('long v = (int)((long)&g + 1);\n', {X86: ('3:10', '3:10'), ARM: (None, None), A64: ('3:10', '3:10')}),  # q65.c
    ('long v[2][1] = { { 1 }, { (long)&g ? (long)&g & 1 : 0 } };\n', ('3:27', '3:27')),  # q66.c
    ('struct T { int a; long b; } v = { 1, (long)&g * 1 };\n', ('3:47', '3:47')),  # q67.c
    ('long v = (long)&g || g;\n', (None, None)),  # q68.c
    ('long v = 0 && (long)&g * 2;\n', (None, None)),  # q69.c
    ('long v = (long)&g && g;\n', ('3:10', '3:10')),  # q70.c
    ('long v = { (long)&g & 0 };\n', ('3:10', '3:10')),  # r01.c (braces around a scalar: the `{`)
    ('int v = { g };\n', ('3:9', '3:9')),  # r02.c
    ('long v = { (long)&g };\n', (None, None)),  # r03.c
    ('int v = { (long)&g };\n', {X86: ('3:9', '3:9'), ARM: (None, None), A64: ('3:9', '3:9')}),  # r04.c
    ('_Complex double v = (long)&g;\n', ('3:21', '3:21')),  # r05.c
    ('long v = (long)(long)&g;\n', (None, None)),  # r06.c
    ('struct T { int a; } v = { { g } };\n', ('3:27', '3:27')),  # r07.c
    ('int v[2] = { 1, { g } };\n', ('3:17', '3:17')),  # r08.c
    ('int v = { 1, g };\n', (None, '3:14')),  # r09.c
    ('long v = { (long)&g == 0 };\n', ('3:10', '3:10')),  # r10.c
    ('struct T { long a; int b; } v = { (long)&g, { (int)(long)&g } };\n', {X86: ('3:45', '3:45'), ARM: (None, None), A64: ('3:45', '3:45')}),  # r11.c
    ('int v[2][2] = { { 1, 2 }, { 3, g } };\n', ('3:32', '3:32')),  # r12.c
    ('long v = { { (long)&g & 1 } };\n', ('3:10', '3:12')),  # r13.c
]

# Q4: excess elements of an initializer (not checked for constness; InitListChecker after the whole list is parsed)
EXCESS_CASES = [
    ('int g; int a[1] = {1, g};\n', (None, '1:23')),  # x01.c
    ('int f(void); int a[1] = {1, f()};\n', (None, '1:29')),  # x02.c
    ('int a[1] = {1, 2, 1/0};\n', (None, '1:16')),  # x03.c
    ('struct P {int x, y;}; int g; struct P p = {1, 2, { g }};\n', (None, '1:50')),  # x04.c
    ('int a[1] = { 1, 2, undeclared_q };\n', ('1:20', '1:20')),  # x05.c
    ('int g; int x = { 1, g };\n', (None, '1:21')),  # x06.c
    ('int g; char s[2] = { "a", g };\n', (None, '1:27')),  # x07.c
    ('struct P {int x, y;}; int g; struct P p = { 1, 2, g };\n', (None, '1:51')),  # x08.c
    ('int g; int a[2][1] = { {1, g}, {2} };\n', (None, '1:28')),  # x09.c
    ('int g; int a[1] = { [0] = 1, g };\n', (None, '1:30')),  # x10.c
    ('int g; int a[1] = { g, 1 };\n', ('1:21', '1:24')),  # x11.c
    ('int g; union U { int a; float b; } u = { 1, g };\n', (None, '1:45')),  # x12.c
    ('int g; int a[1] = { [0] = g, [0] = 1 };\n', (None, None)),  # x13.c
    ('int g; int a[] = { 1, g };\n', ('1:23', '1:23')),  # x14.c
    ('int g; int a[1] = { 1, (long)&g & 0 };\n', (None, '1:24')),  # x15.c
    ('struct P {int x, y;}; int g; struct P p = { .y = 1, g };\n', (None, '1:53')),  # x16.c
    ('int g; int a[1] = { 1, { g } };\n', (None, '1:24')),  # x17.c
    ('void h(void) { int l; static int a[1] = { 1, l }; }\n', (None, '1:46')),  # x18.c
    ('int g; int a[1] = { 1, g, 1/0 };\n', (None, '1:24')),  # x19.c
    ('int g; int a[1] = { 1, 2 }, b = g;\n', ('1:33', '1:24')),  # x20.c
    ('int g; struct { int x; } s[1] = { { 1 }, { g } };\n', (None, '1:42')),  # x21.c
    ('int g; int a[1] = { 1, sizeof(int[g]) };\n', (None, '1:24')),  # x22.c
    ('int a[1] = { 1, undeclared_q };\n', ('1:17', '1:17')),  # x23.c
    ('int a[1] = { 1, 2 }; int b = undeclared_q;\n', ('1:30', '1:17')),  # x24.c
    ('int a[1] = { 1, 2, (undeclared_q) + 1 };\n', ('1:21', '1:21')),  # x25.c
    ('int a[1] = { 1, 2 + undeclared_q };\n', ('1:21', '1:21')),  # x26.c
    ('int x = { 1, undeclared_q };\n', ('1:14', '1:14')),  # x27.c
    ('int g; int a[1][1] = { { 1, g } };\n', (None, '1:29')),  # x28.c
    ('int g; struct P {int x, y;}; struct P p[1] = { 1, 2, g };\n', (None, '1:54')),  # x29.c
    ('int g; int a[1] = { [0] = 1, [0] = g };\n', ('1:36', '1:36')),  # x30.c
]


@pytest.mark.parametrize("target", [X86, ARM, A64])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_builtin_redeclarations(tmp_path, target, mode):
    cases = [(text, (gnu, strict)) for t, text, gnu, strict in BUILTIN_DECLS if t == target]
    check(tmp_path, cases, mode, target)


@pytest.mark.parametrize("target", [X86, ARM, A64])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_static_initializers(tmp_path, target, mode):
    check(tmp_path, STATIC_CASES, mode, target, STATIC_HEAD)


@pytest.mark.parametrize("target", [X86, ARM, A64])
@pytest.mark.parametrize("mode", ["gnu", "strict"])
def test_excess_initializer_elements(tmp_path, target, mode):
    check(tmp_path, EXCESS_CASES, mode, target)


# Q2: the implicit declaration types, spelled as clang -ast-dump prints them (the whole tables are compared by
# C:/tmp/mq9/bt/cmp.py; spec §12.22.6)
DECLARED_TYPES = [
    (X86, "__builtin_acosf128", "__float128 (__float128)"),
    (X86, "__builtin_ia32_vcvtph2ps", "__attribute__((__vector_size__(4 * sizeof(float)))) float "
                                      "(__attribute__((__vector_size__(8 * sizeof(short)))) short)"),
    (X86, "__builtin_ia32_cvtneps2bf16_256_mask", "__attribute__((__vector_size__(8 * sizeof(__bf16)))) __bf16 "
     "(__attribute__((__vector_size__(8 * sizeof(float)))) float, __attribute__((__vector_size__(8 * sizeof(__bf16)))) "
     "__bf16, unsigned char)"),
    (X86, "__builtin_ia32_maskloadpd", "__attribute__((__vector_size__(2 * sizeof(double)))) double "
     "(__attribute__((__vector_size__(2 * sizeof(double)))) double const *, "
     "__attribute__((__vector_size__(2 * sizeof(long long)))) long long)"),
    (X86, "__rdtsc", "unsigned long long (void)"),
    (X86, "_mm_clflush", "void (const void *)"),
    (ARM, "__builtin_neon_vaddq_v", "__attribute__((__vector_size__(16 * sizeof(signed char)))) signed char "
     "(__attribute__((__vector_size__(16 * sizeof(signed char)))) signed char, "
     "__attribute__((__vector_size__(16 * sizeof(signed char)))) signed char, int)"),
    (ARM, "__builtin_neon_vaddh_f16", "__fp16 (__fp16, __fp16)"),
    (ARM, "__clear_cache", "void (void *, void *)"),
    (A64, "__builtin_sve_svabs_s8_z", "__SVInt8_t (__SVBool_t, __SVInt8_t)"),
    (A64, "__builtin_sve_svget_neonq_u16", "__attribute__((__vector_size__(16 * sizeof(unsigned short)))) unsigned "
     "short (__clang_svuint16x2_t)"),
    (A64, "__builtin_sve_svdup_neonq_s64", "__SVInt32_t (__attribute__((__vector_size__(4 * sizeof(int)))) int)"),
    (A64, "__builtin_sme_svread_hor_za8_s8_vg2", "__clang_svint8x2_t (unsigned long, unsigned int)"),
    (A64, "__builtin_sve_svpext_lane_c8", "__SVBool_t (__SVCount_t, unsigned long)"),
    (A64, "__builtin_sve_svld1_u8_x2", "__clang_svuint8x2_t (__SVCount_t, const unsigned char *)"),
]

SPELL = """
import json, sys
from orionparser.graph.c_builder import CGraphBuilder
from orionparser.graph.c_decls import DeclChecks
b = object.__new__(CGraphBuilder); b.unit = None
b.scopes = [{}]; b.tags = [{}]; b.typedef_ct = {}; b.typedef_ft = {}
def sp(t):
    if t[0] == "f":
        args = ", ".join([sp(x) for x in t[2]] + (["..."] if t[3] else [])) or "void"
        return f"{sp(t[1])} ({args})"
    if t[0] == "p":
        return sp(t[1]) + " *" + "".join(" " + q for q in sorted(t[2]))
    return DeclChecks.builtin_spelling(t)
print(json.dumps([sp(b.builtin_declared_type(n)) for n in sys.argv[1:]]))
"""


@pytest.mark.parametrize("target", [X86, ARM, A64])
def test_builtin_declared_types(target):
    names = [n for t, n, _ in DECLARED_TYPES if t == target]
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", SPELL, *names], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    norm = lambda s: re.sub(r"\s*\*\s*", "*", s)
    assert [norm(s) for s in json.loads(run.stdout)] == [norm(s) for t, _, s in DECLARED_TYPES if t == target]


def test_builtin_decl_table_has_lf_line_endings_and_runtime_set():
    data = (ROOT / "src/orionparser/languages/c/clang_builtin_decls.py").read_bytes()
    assert b"\r" not in data
    from orionparser.languages.c import clang_builtin_decls as D
    assert "__clear_cache" in D.RUNTIME_ARM and "__clear_cache" in D.RUNTIME_AARCH64
    assert "_mm_clflush" in D.HEADER_X86 and "_mm_clflush" not in D.LIBRARY_X86
    assert "_mm_prefetch" in D.EXTRA_X86
