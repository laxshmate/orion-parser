"""Regressions for the ninth independent audit of the C analysis, Maker S's items (2026-12-12,
docs/specs/c-property-graph-spec.md §12.22.7): the types `_Float16`, `__fp16`, `__bf16` and `__NSConstantString`
(S1), vector types in redeclarations (vector_size / ext_vector_type / neon vectors, SVE types; S2),
`__float128` where the target has none (S3) and `__builtin_vectorelements` (S4).  Every expectation is the first
error Clang 18.1.8 reports (-std=c17 -nostdinc; GNU mode -fgnu-keywords, strict mode -pedantic-errors), on x86-64,
ARM (arm-linux-musleabi) and AArch64, as "line:col" or None."""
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
X86, ARM, A64 = "x86_64-linux-gnu", "arm-linux-musleabi", "aarch64-linux-gnu"
TARGETS = {"x86": X86, "arm": ARM, "a64": A64}


def first_errors(tmp_path, texts, mode, target):
    """Orion's first error ("line:col") or None for each of ``texts`` (one fresh process: the type tables read
    ORION_CLANG_TARGET when the analysis starts)."""
    names = []
    for index, text in enumerate(texts):
        path = tmp_path / f"t{index}_{mode}_{target[:3]}.c"
        path.write_text(text, encoding="utf-8", newline="\n")
        names.append(str(path))
    listing = tmp_path / f"names_{mode}_{target[:3]}.json"
    listing.write_text(json.dumps(names), encoding="utf-8")
    env = dict(os.environ, ORION_CLANG_TARGET=target, PYTHONPATH=SRC, PYTHONUTF8="1")
    env.pop("ORION_C_TARGET", None)
    run = subprocess.run([sys.executable, "-c", RUN, str(listing), mode], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr[-800:]
    return json.loads(run.stdout.strip().splitlines()[-1])


# (source, expected (gnu, strict) or {target: (gnu, strict)}); the comment is the variant's name
CASES = [
    ('_Float16 x;\n', (None, None)),  # t1_float16_decl
    ('_Static_assert(sizeof(_Float16) == 2, "");\n_Static_assert(_Alignof(_Float16) == 2, "");\n', (None, None)),  # t1_float16_sizeof
    ('_Static_assert(sizeof(_Float16) == 4, "");\n', ('1:16', '1:16')),  # t1_float16_sizeof_bad
    ('_Float16 f(_Float16 a) { return a; }\n', (None, None)),  # t1_float16_param
    ('_Float16 a, b;\nvoid f(void) { a + b; a * b; a / b; a - b; -a; +a; !a; a < b; a == b; a && b; a ? 1 : 2; }\n', (None, None)),  # t1_float16_arith
    ('_Float16 a;\nvoid f(void) { a + 1; 1 + a; a * 2.0; a + 1.0f; (int)a; (double)a; a = 3; }\n', (None, None)),  # t1_float16_arith_int
    ('_Float16 a;\nvoid f(void) { a % 2; }\n', ('2:18', '2:18')),  # t1_float16_mod
    ('_Float16 a;\nvoid f(void) { a << 1; }\n', ('2:18', '2:18')),  # t1_float16_shift
    ('_Float16 a;\nvoid f(void) { ~a; }\n', ('2:16', '2:16')),  # t1_float16_bitnot
    ('_Float16 a; float f1; double d; long double ld; int i; _Bool b;\nvoid f(void) { a = f1; f1 = a; d = a; a = d; ld = a; a = ld; i = a; a = i; b = a; a = b; (void *)a; (long)a; }\n', ('2:98', '2:98')),  # t1_float16_cast
    ('_Float16 _Complex c;\n', (None, None)),  # t1_float16_complex
    ('_Float16 a;\nvoid f(void) { int r = _Generic(+a, float: 1, default: 2); int s = _Generic(a * 1, float: 1, _Float16: 2, default: 3); }\n_Static_assert(_Generic((_Float16)1 + (_Float16)1, float: 1, _Float16: 2, default: 3) == 2, "");\n', (None, None)),  # t1_float16_generic_prom
    ('_Float16 a = 1.0f16;\n_Static_assert(sizeof(1.0f16) == 2, "");\n', (None, None)),  # t1_float16_lit_f16
    ('_Static_assert((_Float16)0.1 + (_Float16)0.2 == (_Float16)0.3, "");\n', ('1:16', '1:16')),  # t1_float16_const_ops
    ('struct S { _Float16 m; int n; };\nstruct T { _Float16 b : 3; };\n', ('2:21', '2:21')),  # t1_float16_struct
    ('_Float16 a;\nvoid f(void) { switch (a) { default:; } }\n', ('2:16', '2:16')),  # t1_float16_switch
    ('_Float16 a; int arr[3];\nvoid f(void) { arr[a]; }\n', ('2:19', '2:19')),  # t1_float16_index
    ('unsigned _Float16 x;\n', ('1:1', '1:1')),  # t1_float16_unsigned
    ('long _Float16 x;\n', ('1:1', '1:1')),  # t1_float16_long
    ('_Float16 f(void);\nfloat f(void);\n', ('2:7', '2:7')),  # t1_float16_compat
    ('typedef _Float16 v4 __attribute__((vector_size(8)));\nv4 a;\nvoid f(void) { a + a; }\n', (None, None)),  # t1_float16_vec
    ('typedef float F __attribute__((mode(HF)));\nF a;\n', (None, None)),  # t1_float16_attr_mode
    ('void v(int, ...);\n_Float16 a;\nvoid f(void) { v(1, a); }\n', (None, None)),  # t1_float16_vararg
    ('_Float16 a;\n__typeof__(a) b;\n_Static_assert(__builtin_types_compatible_p(_Float16, __typeof__(a)), "");\n_Static_assert(!__builtin_types_compatible_p(_Float16, float), "");\n', (None, None)),  # t1_float16_typeof
    ('__fp16 x;\n', (None, None)),  # t1_fp16_decl
    ('_Static_assert(sizeof(__fp16) == 2, "");\n_Static_assert(_Alignof(__fp16) == 2, "");\n', (None, None)),  # t1_fp16_sizeof
    ('__fp16 f(__fp16 a) { return a; }\n', {X86: ('1:8', '1:8'), ARM: (None, None), A64: (None, None)}),  # t1_fp16_param
    ('__fp16 a;\nvoid f(void) { ~a; }\n', ('2:16', '2:16')),  # t1_fp16_bitnot
    ('__fp16 a, b;\nvoid f(void) { a + b; a * b; a / b; a - b; -a; +a; !a; a < b; a == b; a && b; a ? 1 : 2; }\n', (None, None)),  # t1_fp16_arith
    ('__fp16 a; float f1; double d; long double ld; int i; _Bool b;\nvoid f(void) { a = f1; f1 = a; d = a; a = d; ld = a; a = ld; i = a; a = i; b = a; a = b; (void *)a; (long)a; }\n', ('2:98', '2:98')),  # t1_fp16_cast
    ('__fp16 _Complex c;\n', ('1:8', '1:8')),  # t1_fp16_complex
    ('__fp16 a;\nvoid f(void) { int r = _Generic(+a, float: 1, default: 2); int s = _Generic(a * 1, float: 1, __fp16: 2, default: 3); }\n_Static_assert(_Generic((__fp16)1 + (__fp16)1, float: 1, __fp16: 2, default: 3) == 2, "");\n', ('3:16', '3:16')),  # t1_fp16_generic_prom
    ('__fp16 a;\n_Static_assert(sizeof(a + a) == sizeof(__fp16), "");\n_Static_assert(sizeof(a + 1.0f) == 4, "");\n', ('2:16', '2:16')),  # t1_fp16_sizeof_expr
    ('_Static_assert((__fp16)0.1 + (__fp16)0.2 == (__fp16)0.3, "");\n', ('1:16', '1:16')),  # t1_fp16_const_ops
    ('signed __fp16 x;\n', ('1:1', '1:1')),  # t1_fp16_signed
    ('short __fp16 x;\n', ('1:1', '1:1')),  # t1_fp16_short
    ('__fp16 double x;\n', ('1:8', '1:8')),  # t1_fp16_double2
    ('void f(register __fp16 a) { a + a; }\n', {X86: ('1:24', '1:24'), ARM: (None, None), A64: (None, None)}),  # t1_fp16_regparam
    ('__fp16 f(a) __fp16 a; { return a; }\n', {X86: ('1:8', '1:8'), ARM: (None, None), A64: (None, None)}),  # t1_fp16_kr
    ('__fp16 f(void) { return; }\n', {X86: ('1:8', '1:8'), ARM: ('1:18', '1:18'), A64: ('1:18', '1:18')}),  # t1_fp16_ret_void
    ('typedef __fp16 v4 __attribute__((vector_size(8)));\nv4 a;\nvoid f(void) { a + a; }\n', (None, None)),  # t1_fp16_vec
    ('typedef __fp16 F __attribute__((mode(HF)));\nF a;\n', (None, None)),  # t1_fp16_attr_mode_h
    ('__fp16 (*fp)(__fp16);\ntypedef __fp16 T;\nT t;\nvoid f(__fp16 x[]);\n', {X86: ('1:10', '1:10'), ARM: (None, None), A64: (None, None)}),  # t1_fp16_fn_ptr
    ('__fp16 f(void);\nfloat f(void);\n', {X86: ('1:8', '1:8'), ARM: ('2:7', '2:7'), A64: ('2:7', '2:7')}),  # t1_fp16_compat
    ('__bf16 x;\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t1_bf16_decl
    ('_Static_assert(sizeof(__bf16) == 2, "");\n_Static_assert(_Alignof(__bf16) == 2, "");\n', {X86: (None, None), ARM: ('1:23', '1:23'), A64: (None, None)}),  # t1_bf16_sizeof
    ('__bf16 f(__bf16 a) { return a; }\n', {X86: (None, None), ARM: ('1:10', '1:10'), A64: (None, None)}),  # t1_bf16_param
    ('__bf16 a, b;\nvoid f(void) { a + b; a * b; a / b; a - b; -a; +a; !a; a < b; a == b; a && b; a ? 1 : 2; }\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t1_bf16_arith
    ('__bf16 _Complex c;\n', ('1:8', '1:8')),  # t1_bf16_complex
    ('__bf16 a;\nvoid f(void) { int r = _Generic(+a, float: 1, default: 2); int s = _Generic(a * 1, float: 1, __bf16: 2, default: 3); }\n_Static_assert(_Generic((__bf16)1 + (__bf16)1, float: 1, __bf16: 2, default: 3) == 2, "");\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t1_bf16_generic_prom
    ('__bf16 f(a) __bf16 a; { return a; }\n', {X86: (None, None), ARM: ('1:13', '1:13'), A64: (None, None)}),  # t1_bf16_kr
    ('__bf16 a = 1.0bf16;\n', {X86: ('1:15', '1:15'), ARM: ('1:1', '1:1'), A64: ('1:15', '1:15')}),  # t1_bf16_lit_bf16
    ('typedef __bf16 v4 __attribute__((vector_size(8)));\nv4 a;\nvoid f(void) { a + a; }\n', {X86: (None, None), ARM: ('1:9', '1:9'), A64: (None, None)}),  # t1_bf16_vec
    ('__bf16 a; float f1; double d; long double ld; int i; _Bool b;\nvoid f(void) { a = f1; f1 = a; d = a; a = d; ld = a; a = ld; i = a; a = i; b = a; a = b; (void *)a; (long)a; }\n', {X86: ('2:98', '2:98'), ARM: ('1:1', '1:1'), A64: ('2:98', '2:98')}),  # t1_bf16_cast
    ('__bf16 a;\n__bf16 *p = &a;\nint i = (int)a;\n', {X86: ('3:9', '3:9'), ARM: ('1:1', '1:1'), A64: ('3:9', '3:9')}),  # t1_bf16_static_ptr
    ('_Static_assert((__bf16)1 / (__bf16)3 * 3 == 1, "");\n_Static_assert((int)((__bf16)1000 * (__bf16)1000) == 1000000, "");\n', {X86: ('2:16', '1:16'), ARM: ('1:17', '1:17'), A64: ('2:16', '1:16')}),  # t1_bf16_const_ops2
    ('_Atomic __bf16 a;\nvoid f(void) { a = 1; a += 1; a++; }\n', {X86: (None, None), ARM: ('1:9', '1:9'), A64: (None, None)}),  # t1_bf16_atomic
    ('__bf16 g(__bf16 a);\nvoid h(void) { g(1); }\n', {X86: (None, None), ARM: ('1:10', '1:10'), A64: (None, None)}),  # t1_bf16_decl_fn
    ('__bf16 (*fp)(__bf16);\ntypedef __bf16 T;\nT t;\nvoid f(__bf16 x[]);\n', {X86: (None, None), ARM: ('1:14', '1:14'), A64: (None, None)}),  # t1_bf16_fn_ptr
    ('__NSConstantString *p;\n', (None, None)),  # t1_nscs
    ('typedef const __NSConstantString * R;\nR r;\n', (None, None)),  # t1_nscs_const
    ('_Static_assert(sizeof(__NSConstantString) > 0, "");\n', (None, None)),  # t1_nscs_sizeof
    ('void f(void) { void *p = __builtin___NSStringMakeConstantString("x"); }\n', (None, '1:22')),  # t1_nscs_builtin2
    ('typedef long long __v2di __attribute__((__vector_size__(16)));\n__v2di __builtin_ia32_pmuludq128(__v2di, __v2di);\n', {X86: ('2:8', '2:8'), ARM: (None, None), A64: (None, None)}),  # t2_vb_x86_ll
    ('typedef unsigned char __v16qu __attribute__((__vector_size__(16)));\n__v16qu __builtin_ia32_pshufb128(__v16qu, __v16qu);\n', {X86: ('2:9', '2:9'), ARM: (None, None), A64: (None, None)}),  # t2_vb_x86_pshufb_u
    ('typedef int v4 __attribute__((vector_size(16)));\nv4 f(v4);\nv4 f(v4);\n', (None, None)),  # t2_v_redecl_same
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f4 __attribute__((vector_size(16)));\nv4 f(v4);\nf4 f(f4);\n', ('4:4', '4:4')),  # t2_v_redecl_elem
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef int v2 __attribute__((vector_size(8)));\nv4 f(v4);\nv2 f(v2);\n', ('4:4', '4:4')),  # t2_v_redecl_len
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef int e4 __attribute__((ext_vector_type(4)));\nv4 f(v4);\ne4 f(e4);\n', (None, None)),  # t2_v_redecl_ext
    ('typedef int v4 __attribute__((vector_size(16)));\nv4 f(v4);\nint f(int);\n', ('3:5', '3:5')),  # t2_v_redecl_int
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef unsigned v4u __attribute__((vector_size(16)));\nv4 f(v4);\nv4u f(v4u);\n', ('4:5', '4:5')),  # t2_v_redecl_sign
    ('typedef char c16 __attribute__((vector_size(16)));\ntypedef signed char sc16 __attribute__((vector_size(16)));\nc16 f(c16);\nsc16 f(sc16);\n', ('4:6', '4:6')),  # t2_v_redecl_char
    ('typedef int n4 __attribute__((neon_vector_type(4)));\ntypedef int v4 __attribute__((vector_size(16)));\nn4 f(n4);\nv4 f(v4);\n', {X86: ('1:31', '1:31'), ARM: ('1:31', '1:31'), A64: (None, None)}),  # t2_v_redecl_neon
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f4 __attribute__((vector_size(16)));\nv4 *p; f4 *q;\nvoid g(void) { p = q; }\n', (None, '4:18')),  # t2_v_ptr_conv
    ('typedef int v4 __attribute__((vector_size(16)));\n_Static_assert(sizeof(v4) == 16, "");\n_Static_assert(_Alignof(v4) == 16, "");\n', {X86: (None, None), ARM: ('3:16', '3:16'), A64: (None, None)}),  # t2_v_sizeof
    ('typedef int n4 __attribute__((neon_vector_type(4)));\n_Static_assert(sizeof(n4) == 16, "");\n_Static_assert(_Alignof(n4) == 16, "");\n', {X86: ('1:31', '1:31'), ARM: ('1:31', '1:31'), A64: (None, None)}),  # t2_v_sizeof_neon
    ('typedef int n2 __attribute__((neon_vector_type(2)));\n_Static_assert(sizeof(n2) == 8, "");\n_Static_assert(_Alignof(n2) == 8, "");\n', {X86: ('1:31', '1:31'), ARM: ('1:31', '1:31'), A64: (None, None)}),  # t2_v_sizeof_neon8
    ('typedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(sizeof(e3) == 16, "");\n', (None, None)),  # t2_v_ext_len3
    ('typedef int v3 __attribute__((vector_size(12)));\n', (None, None)),  # t2_v_bad_len
    ('typedef struct S {int a;} S;\ntypedef S v __attribute__((vector_size(16)));\n', ('2:28', '2:28')),  # t2_v_bad_elem
    ('typedef int *v __attribute__((vector_size(16)));\n', ('1:31', '1:31')),  # t2_v_bad_ptr
    ('typedef int v __attribute__((vector_size(0)));\n', ('1:30', '1:30')),  # t2_v_bad_size0
    ('typedef int v __attribute__((vector_size(6)));\n', ('1:30', '1:30')),  # t2_v_bad_nonmul
    ('typedef int __attribute__((neon_vector_type(3))) l2;\nl2 a;\n', ('1:28', '1:28')),  # t2_v_neon_bad
    ('typedef __bf16 __attribute__((neon_vector_type(4))) h4;\nh4 a;\n', {X86: ('1:31', '1:31'), ARM: ('1:9', '1:9'), A64: (None, None)}),  # t2_v_neon_bf
    ('typedef double __attribute__((neon_vector_type(2))) d2;\nd2 a;\n', {X86: ('1:31', '1:31'), ARM: ('1:31', '1:31'), A64: (None, None)}),  # t2_v_neon_dbl
    ('typedef _Float16 __attribute__((neon_vector_type(4))) h4;\nh4 a;\n', ('1:33', '1:33')),  # t2_v_neon_f16b
    ('typedef float __attribute__((neon_vector_type(4))) f4;\nf4 a;\n', {X86: ('1:30', '1:30'), ARM: ('1:30', '1:30'), A64: (None, None)}),  # t2_v_neon_float
    ('typedef long long __attribute__((neon_vector_type(2))) l2;\nl2 a;\n', {X86: ('1:34', '1:34'), ARM: ('1:34', '1:34'), A64: (None, None)}),  # t2_v_neon_i128
    ('typedef signed char __attribute__((neon_polyvector_type(8))) p8;\np8 a;\ntypedef unsigned char __attribute__((neon_polyvector_type(8))) p8u;\np8u b;\n', ('1:36', '1:36')),  # t2_v_neon_poly
    ('typedef int __attribute__((neon_vector_type(4))) l4;\nl4 a;\n', {X86: ('1:28', '1:28'), ARM: ('1:28', '1:28'), A64: (None, None)}),  # t2_v_neon_x86
    ('__SVInt32_t f(__SVInt32_t);\n__SVFloat32_t f(__SVFloat32_t);\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('2:15', '2:15')}),  # t2_v_sve_wrong
    ('__SVFloat32_t __builtin_sve_svadd_s32_x(__SVBool_t, __SVFloat32_t, __SVFloat32_t);\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('1:15', '1:15')}),  # t2_v_sve_builtin_wrong
    ('__SVInt32_t a;\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('1:13', '1:13')}),  # t2_v_sve
    ('__SVInt32_t arr[2];\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('1:16', '1:16')}),  # t2_v_sve_array
    ('struct S { __SVInt32_t m; };\n', {X86: ('1:12', '1:12'), ARM: ('1:12', '1:12'), A64: ('1:24', '1:24')}),  # t2_v_sve_member
    ('__SVInt32_t f(__SVInt32_t);\n__SVInt32_t f(__SVInt32_t);\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t2_v_sve_fn
    ('__SVInt32_t *p;\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t2_v_sve_ptr
    ('__clang_svint32x2_t a;\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('1:21', '1:21')}),  # t2_v_sve_x2
    ('typedef signed char __attribute__((neon_polyvector_type(16))) poly8x16_t;\npoly8x16_t __builtin_neon_vabsq_v(poly8x16_t, int);\n', ('1:36', '1:36')),  # t2_vb_a64_neon_poly
    ('typedef int v4 __attribute__((__vector_size__(16)));\nv4 __builtin_neon_vabsq_v(v4, int);\n', {X86: (None, None), ARM: ('2:4', '2:4'), A64: ('2:4', '2:4')}),  # t2_vb_a64_wrong_gcc
    ('__fp16 f(void);\n', {X86: ('1:8', '1:8'), ARM: (None, None), A64: (None, None)}),  # t3_h01
    ('void f(__fp16);\n', {X86: ('1:14', '1:14'), ARM: (None, None), A64: (None, None)}),  # t3_h03
    ('void (*fp)(__fp16 a);\n', {X86: ('1:19', '1:19'), ARM: (None, None), A64: (None, None)}),  # t3_h06
    ('typedef __fp16 H;\nH f(void);\n', {X86: ('2:3', '2:3'), ARM: (None, None), A64: (None, None)}),  # t3_h08
    ('typedef __fp16 H;\nvoid f(H a);\n', {X86: ('2:10', '2:10'), ARM: (None, None), A64: (None, None)}),  # t3_h09
    ('void f(__fp16 a[2]);\n', (None, None)),  # t3_h11
    ('void f(int n, __fp16 a, __fp16 b);\n', {X86: ('1:22', '1:22'), ARM: (None, None), A64: (None, None)}),  # t3_h12
    ('__fp16 (*fp)(void);\n', {X86: ('1:10', '1:10'), ARM: (None, None), A64: (None, None)}),  # t3_h13
    ('void g(void) { (__fp16 (*)(void))0; }\n', {X86: ('1:26', '1:26'), ARM: (None, None), A64: (None, None)}),  # t3_h15
    ('void g(void) { (void (*)(__fp16))0; }\n', {X86: ('1:32', '1:32'), ARM: (None, None), A64: (None, None)}),  # t3_h16
    ('void f(a) __fp16 a; { }\n', {X86: ('1:18', '1:18'), ARM: (None, None), A64: (None, None)}),  # t3_h18
    ('void f(__fp16 a) {}\n', {X86: ('1:15', '1:15'), ARM: (None, None), A64: (None, None)}),  # t3_h21
    ('extern __fp16 f(void), g;\n', {X86: ('1:15', '1:15'), ARM: (None, None), A64: (None, None)}),  # t3_h25
    ('int f(__fp16 (*cb)(void));\n', {X86: ('1:16', '1:16'), ARM: (None, None), A64: (None, None)}),  # t3_h27
    ('void f(void) { __fp16 x; __typeof__(x) g(void); }\n', {X86: ('1:40', '1:40'), ARM: (None, None), A64: (None, None)}),  # t3_h31
    ('void g(void) { sizeof(void(__fp16)); }\n', {X86: ('1:34', '1:34'), ARM: (None, '1:16'), A64: (None, '1:16')}),  # t3_h36
    ('void g(__fp16 (void));\n', {X86: ('1:16', '1:16'), ARM: (None, None), A64: (None, None)}),  # t3_h37
    ('void (*g(void))(__fp16);\n', {X86: ('1:23', '1:23'), ARM: (None, None), A64: (None, None)}),  # t3_h40
    ('__bf16 f(void);\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t3_b01
    ('void f(__bf16 a);\n', {X86: (None, None), ARM: ('1:8', '1:8'), A64: (None, None)}),  # t3_b02
    ('void f(__bf16 *a) { *a; }\n__bf16 *g(void);\n', {X86: (None, None), ARM: ('1:8', '1:8'), A64: (None, None)}),  # t3_b04
    ('__float128 f(__float128 a);\n', {X86: (None, None), ARM: ('1:14', '1:14'), A64: ('1:14', '1:14')}),  # t3_b07
    ('void f(void) { __float128 a; }\n', {X86: (None, None), ARM: ('1:16', '1:16'), A64: ('1:16', '1:16')}),  # t3_b08
    ('__float128 *f(void);\nvoid f2(void) { (__float128)1; }\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: ('1:1', '1:1')}),  # t3_b09
    ('typedef __float128 T;\nT f;\n', {X86: (None, None), ARM: ('1:9', '1:9'), A64: ('1:9', '1:9')}),  # t3_b10
    ('void f(void) { 1.0q; _Static_assert(sizeof(1.0q)==16,""); }\n', (None, None)),  # t3_b11
    ('void f(void) { sizeof(__float128); }\n', {X86: (None, None), ARM: ('1:23', '1:23'), A64: ('1:23', '1:23')}),  # t3_b13
    ('_Complex __float128 c;\n', {X86: (None, None), ARM: ('1:10', '1:10'), A64: ('1:10', '1:10')}),  # t3_b14
    ('__float128 f(void) { return 0; }\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: ('1:1', '1:1')}),  # t3_b16
    ('void f(__float128 a) {}\n', {X86: (None, None), ARM: ('1:8', '1:8'), A64: ('1:8', '1:8')}),  # t3_b17
    ('__float128 a;\n__float128 b;\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: ('1:1', '1:1')}),  # t3_b19
    ('void f(void) { __typeof__(__float128) a; }\n', {X86: (None, None), ARM: ('1:27', '1:27'), A64: ('1:27', '1:27')}),  # t3_b20
    ('void f(void) { _Generic(0, __float128: 1, default: 2); }\n', {X86: (None, None), ARM: ('1:28', '1:28'), A64: ('1:28', '1:28')}),  # t3_b21
    ('long __float128 a;\n', ('1:1', '1:1')),  # t3_b26
    ('unsigned __float128 a;\n', ('1:1', '1:1')),  # t3_b28
    ('_Complex __float128 f(void);\n', {X86: (None, None), ARM: ('1:10', '1:10'), A64: ('1:10', '1:10')}),  # t3_b29
    ('__float128 f(__float128 a) { return a; }\n__float128 g(void);\n', {X86: (None, None), ARM: ('1:14', '1:14'), A64: ('1:14', '1:14')}),  # t3_b34
    ('typedef float T __attribute__((mode(TF)));\nT x;\n', {X86: (None, None), ARM: ('1:32', '1:32'), A64: (None, None)}),  # t3_b36
    ('__int128 a;\n', {X86: (None, None), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t3_b37
    ('void f(void) { __builtin_vectorelements; }\n', ('1:40', '1:40')),  # t3_b38
    ('extern __SVInt32_t a;\n', {X86: ('1:8', '1:8'), ARM: ('1:8', '1:8'), A64: ('1:20', '1:20')}),  # t4_s01
    ('void f(void) { static __SVInt32_t a; }\n', {X86: ('1:23', '1:23'), ARM: ('1:23', '1:23'), A64: ('1:35', '1:35')}),  # t4_s02
    ('void f(void) { extern __SVInt32_t a; }\n', {X86: ('1:23', '1:23'), ARM: ('1:23', '1:23'), A64: ('1:35', '1:35')}),  # t4_s03
    ('_Thread_local __SVInt32_t a;\n', {X86: ('1:15', '1:15'), ARM: ('1:15', '1:15'), A64: ('1:27', '1:27')}),  # t4_s05
    ('__SVInt32_t *p;\n__SVInt32_t **q;\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: (None, None)}),  # t4_s07
    ('typedef __SVInt32_t T;\nT g(T);\n', {X86: ('1:9', '1:9'), ARM: ('1:9', '1:9'), A64: (None, None)}),  # t4_s08
    ('struct S { __SVInt32_t *p; };\n', {X86: ('1:12', '1:12'), ARM: ('1:12', '1:12'), A64: (None, None)}),  # t4_s09
    ('union U { __SVInt32_t m; };\n', {X86: ('1:11', '1:11'), ARM: ('1:11', '1:11'), A64: ('1:23', '1:23')}),  # t4_s10
    ('void f(__SVInt32_t a) { __SVInt32_t b[2]; }\n', {X86: ('1:8', '1:8'), ARM: ('1:8', '1:8'), A64: ('1:38', '1:38')}),  # t4_s11
    ('void f(__SVInt32_t a[2]) { }\n', {X86: ('1:8', '1:8'), ARM: ('1:8', '1:8'), A64: ('1:21', '1:21')}),  # t4_s12
    ('struct S { int a; __SVInt32_t b; };\n', {X86: ('1:19', '1:19'), ARM: ('1:19', '1:19'), A64: ('1:31', '1:31')}),  # t4_s32
    ('typedef __SVInt32_t T[2];\n', {X86: ('1:9', '1:9'), ARM: ('1:9', '1:9'), A64: ('1:22', '1:22')}),  # t4_s35
    ('__SVInt32_t f(void);\nvoid g(void) { f(); __SVInt32_t x = f(); }\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('2:33', '2:33')}),  # t4_s36
    ('__SVBool_t a1; __SVCount_t a2; __SVFloat64_t a3; __SVBfloat16_t a4; __SVUint8_t a5;\n', {X86: ('1:1', '1:1'), ARM: ('1:1', '1:1'), A64: ('1:12', '1:12')}),  # t4_s37
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nunsigned long n = __builtin_vectorelements(v4);\n', (None, None)),  # t5_e01
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(__builtin_vectorelements(v4) == 4, "");\n_Static_assert(__builtin_vectorelements(f8) == 8, "");\n_Static_assert(__builtin_vectorelements(e3) == 3, "");\n', (None, None)),  # t5_e03
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(__builtin_vectorelements(v4) == 5, "");\n', ('4:16', '4:16')),  # t5_e04
    ('int a;\nunsigned long n = __builtin_vectorelements(a);\n', ('2:43', '2:43')),  # t5_e05
    ('unsigned long n = __builtin_vectorelements(int);\n', ('1:19', '1:19')),  # t5_e06
    ('unsigned long n = __builtin_vectorelements(int[4]);\n', ('1:19', '1:19')),  # t5_e07
    ('unsigned long n = __builtin_vectorelements();\n', ('1:44', '1:44')),  # t5_e08
    ('unsigned long n = __builtin_vectorelements(1, 2);\n', ('1:43', '1:43')),  # t5_e09
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nv4 a;\nint arr[__builtin_vectorelements(a)];\nenum { E = __builtin_vectorelements(v4) };\n', (None, None)),  # t5_e10
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(v4 *p) { __builtin_vectorelements(p); }\n', ('4:41', '4:41')),  # t5_e12
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(v4 *p) { __builtin_vectorelements(*p); __builtin_vectorelements(p[0]); }\n', (None, None)),  # t5_e13
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(_Generic(__builtin_vectorelements(v4), unsigned long: 1, default: 0), "");\n', {X86: (None, None), ARM: ('4:16', '4:16'), A64: (None, None)}),  # t5_e14
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(_Generic(__builtin_vectorelements(v4), unsigned int: 1, default: 0), "");\n', {X86: ('4:16', '4:16'), ARM: (None, None), A64: ('4:16', '4:16')}),  # t5_e15
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\n_Static_assert(sizeof(__builtin_vectorelements(v4)) == 8, "");\n', {X86: (None, None), ARM: ('4:16', '4:16'), A64: (None, None)}),  # t5_e16
    ('void f(void) { __builtin_vectorelements(void); }\n', ('1:16', '1:16')),  # t5_e17
    ('struct S { int a; };\nvoid f(void) { __builtin_vectorelements(struct S); }\n', ('2:16', '2:16')),  # t5_e18
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(void) { __builtin_vectorelements(v4[2]); }\n', ('4:16', '4:16')),  # t5_e20
    ('void f(void) { __builtin_vectorelements(1.0f); }\n', ('1:40', '1:40')),  # t5_e21
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(void) { __builtin_vectorelements(v4) = 1; }\n', ('4:45', '4:45')),  # t5_e23
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(void) { &__builtin_vectorelements(v4); }\n', ('4:16', '4:16')),  # t5_e24
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(void) { (void)__builtin_vectorelements; }\n', ('4:46', '4:46')),  # t5_e25
    ('typedef signed char c16 __attribute__((vector_size(16)));\n_Static_assert(__builtin_vectorelements(c16) == 16, "");\n', (None, None)),  # t5_e26
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nvoid f(void) { __builtin_vectorelements(sizeof(int)); }\n', ('4:40', '4:40')),  # t5_e30
    ('void f(void) { __builtin_vectorelements(_Bool); }\n', ('1:16', '1:16')),  # t5_e32
    ('typedef int v4 __attribute__((vector_size(16)));\ntypedef float f8 __attribute__((vector_size(32)));\ntypedef int e3 __attribute__((ext_vector_type(3)));\nv4 a;\nvoid f(void) { __builtin_vectorelements(__typeof__(a)); }\n', (None, None)),  # t5_e35
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h+h, _Float16: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g01_ok
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(p+p, double: 1, default: 0), "");\n', {X86: ('2:16', '2:16'), ARM: ('1:94', '1:94'), A64: ('2:16', '2:16')}),  # t6_g03_bad
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h+fl, float: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g05_ok
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h+d, float: 1, default: 0), "");\n', {X86: ('2:16', '2:16'), ARM: ('1:94', '1:94'), A64: ('2:16', '2:16')}),  # t6_g07_bad
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(+p, float: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g10_ok
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h+sh, float: 1, default: 0), "");\n', {X86: ('2:16', '2:16'), ARM: ('1:94', '1:94'), A64: ('2:16', '2:16')}),  # t6_g12_bad
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(i ? h : p, float: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g15_ok
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h=1, _Float16: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g18_ok
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(h++, float: 1, default: 0), "");\n', {X86: ('2:16', '2:16'), ARM: ('1:94', '1:94'), A64: ('2:16', '2:16')}),  # t6_g20_bad
    ('_Float16 h; __fp16 p; float fl; double d; int i; long double ld; short sh; _Bool b; char ch; __bf16 bf;\n_Static_assert(_Generic(1.0f16+1, _Float16: 1, default: 0), "");\n', {X86: (None, None), ARM: ('1:94', '1:94'), A64: (None, None)}),  # t6_g25_ok
    ('void v(int, ...);\n_Float16 h; __fp16 p; __bf16 bf;\nvoid f(void) { v(1, h, p, bf); }\n', {X86: (None, None), ARM: ('2:23', '2:23'), A64: (None, None)}),  # t6_x_va_h
    ('__fp16 p; int i;\n_Static_assert(_Generic(i ? p : p, float: 1, default: 0), "");\n', (None, None)),  # t6_x_pr_cond
    ('__fp16 p; _Float16 h; int i;\n_Static_assert(_Generic(i ? p : h, float: 1, default: 0), "");\n', (None, None)),  # t6_x_pr_cond2
    ('__fp16 p;\n_Static_assert(sizeof(p + p) == 4, "");\n_Static_assert(sizeof(+p) == 4, "");\n_Static_assert(sizeof(p) == 2, "");\n_Static_assert(sizeof(p, p) == 2, "");\n', (None, None)),  # t6_x_pr_sizeof_p
    ('_Float16 h;\n_Static_assert(sizeof(h + h) == 2, "");\n_Static_assert(sizeof(h + 1.0f) == 4, "");\n_Static_assert(sizeof(h + 1.0) == 8, "");\n', (None, None)),  # t6_x_pr_sizeof_h
    ('enum { A = (int)((__fp16)0.1f + (__fp16)0.2f > 0.299f) };\n_Static_assert(A == 1, "");\n', (None, '1:12')),  # t6_x_pr_const1
    ('enum { A = (int)((_Float16)0.1f + (_Float16)0.2f > 0.299f) };\n_Static_assert(A == 0, "");\n', ('2:16', '1:12')),  # t6_x_pr_const2
    ('enum { A = (int)(((_Float16)0.1f + (_Float16)0.2f) * 1000) };\n_Static_assert(A == 300, "");\n', ('2:16', '1:12')),  # t6_x_pr_const3
    ('enum { A = (int)(((__fp16)0.1f + (__fp16)0.2f) * 1000) };\n_Static_assert(A == 300, "");\n', ('2:16', '1:12')),  # t6_x_pr_const4
    ('enum { A = (int)(((__bf16)0.1f + (__bf16)0.2f) * 1000) };\n_Static_assert(A == 300, "");\n', {X86: (None, '1:12'), ARM: ('1:20', '1:20'), A64: (None, '1:12')}),  # t6_x_pr_const5
    ('enum { A = (int)((__bf16)3.14159f * 100000) };\n_Static_assert(A == 3125000, "");\n', {X86: ('2:16', '1:12'), ARM: ('1:19', '1:19'), A64: ('2:16', '1:12')}),  # t6_x_pr_const6
    ('enum { A = (int)((__fp16)65504.0) , B = (int)((__fp16)1e-8 == 0), C = (int)((_Float16)1e5 > 1e38) };\n', (None, '1:12')),  # t6_x_pr_const8
    ('enum { A = __builtin_isinf((_Float16)1e5), B = __builtin_isnan((__fp16)0.0 / 0.0), C = __builtin_isinf((__bf16)1e39) };\n', {X86: (None, '1:48'), ARM: ('1:105', '1:48'), A64: (None, '1:48')}),  # t6_x_pr_const10
    ('enum { A = sizeof((__fp16)1 * 2.0f), B = sizeof((_Float16)1 * 2.0f), C = sizeof(1.0f16 + 1.0f16) };\n_Static_assert(A == 4 && B == 4 && C == 2, "");\n', (None, None)),  # t6_x_pr_const11
    ('enum { A = (int)(1.0f16 / 3) };\n_Static_assert(A == 0, "");\nenum { B = (int)(1.0f16 * 1000 / 3 * 3) };\n_Static_assert(B == 1000, "");\n', (None, '1:12')),  # t6_x_pr_const12
    ('enum { A = (int)((__fp16)2049) , B = (int)((_Float16)2049), C = (int)((__bf16)257) };\n_Static_assert(A == 2048 && B == 2048 && C == 256, "");\n', {X86: (None, '1:12'), ARM: ('1:72', '1:12'), A64: (None, '1:12')}),  # t6_x_pr_const15
    ('enum { A = (int)((__fp16)2049 + 1) };\n_Static_assert(A == 2050, "");\n', ('2:16', '1:12')),  # t6_x_pr_const16
    ('enum { A = (int)((_Float16)2049 + 1) };\n_Static_assert(A == 2049, "");\n', ('2:16', '1:12')),  # t6_x_pr_const17
]


@pytest.mark.parametrize("mode", ["gnu", "strict"])
@pytest.mark.parametrize("key", ["x86", "arm", "a64"])
def test_audit9_s_types(tmp_path, key, mode):
    texts, wanted = [], []
    for text, expected in CASES:
        if isinstance(expected, dict):
            expected = expected[TARGETS[key]]
        texts.append(text)
        wanted.append(expected[0 if mode == "gnu" else 1])
    got = first_errors(tmp_path, texts, mode, TARGETS[key])
    bad = [(t, w, g) for t, w, g in zip(texts, wanted, got) if w != g]
    assert not bad, bad
