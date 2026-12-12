/* _Float16, __fp16 (storage only on x86-64) and __bf16: sizes, arithmetic (the result types), literals with the f16
   suffix, conversions and constant values (audit9 S) */
enum { SZ_F16 = sizeof(_Float16), SZ_FP16 = sizeof(__fp16), SZ_BF16 = sizeof(__bf16) };
_Static_assert(sizeof(_Float16) == 2 && _Alignof(__bf16) == 2, "");
_Static_assert(_Generic((__fp16)1 + (__fp16)1, float: 1, default: 0), "");
_Static_assert(_Generic((_Float16)1 + (_Float16)1, _Float16: 1, default: 0), "");
_Static_assert(_Generic((__bf16)1 + (__bf16)1, __bf16: 1, default: 0), "");
_Static_assert(_Generic((__bf16)1 + (_Float16)1, _Float16: 1, default: 0), "");
_Static_assert(_Generic(1.0f16, _Float16: 1, default: 0), "");
enum { C1 = (int)((_Float16)2049), C2 = (int)((__fp16)2049 + 1), C3 = (int)((__bf16)257) };
_Static_assert(C1 == 2048 && C2 == 2049 && C3 == 256, "");
_Float16 h = 1.5f16;
__fp16 p = 2.0;
__bf16 b = 3.0f;
float add(_Float16 x, __bf16 y, float z, __fp16 *q) {
    __fp16 t = (__fp16)z;
    float r = x + y + z + *q + t;
    h += x;
    p = (__fp16)(p * 2);
    b = (__bf16)(b + y);
    return r + (h > 1.0f16) + (p < 3) + !b;
}
