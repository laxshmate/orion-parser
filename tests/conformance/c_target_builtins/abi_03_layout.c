/* audit8: sizes and alignments of the target (AArch64: long double binary128, va_list 32 bytes; ARM: ILP32) */
#define LP64 (sizeof(long) == 8)
_Static_assert(sizeof(long double) == (LP64 ? 16 : 8) && _Alignof(long double) == (LP64 ? 16 : 8), "long double");
_Static_assert(sizeof(__builtin_va_list) == (LP64 ? 32 : 4) && _Alignof(__builtin_va_list) == (LP64 ? 8 : 4), "va");
_Static_assert(_Alignof(long long) == 8 && _Alignof(double) == 8 && sizeof(void *) == sizeof(long), "pointers");
_Static_assert(sizeof(1.0q) == 16 && __alignof__(1.0q) == 16, "q suffix: __float128 everywhere");
_Static_assert((1.0q + 0x1p-112q) > 1.0q && !((1.0q + 0x1p-113q) > 1.0q), "binary128");
_Static_assert((1.0L + 0x1p-60L > 1.0L) == LP64, "long double precision");
