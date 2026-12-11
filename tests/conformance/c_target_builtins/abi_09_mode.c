/* audit8 R6: mode(TF) is long double on AArch64 (binary128), unsupported on 32-bit ARM; DI / word / pointer */
#define T(x) _Generic((x), int: 1, long: 2, long long: 3, long double: 5, unsigned: 6, unsigned long: 7, default: 9)
#define LP64 (sizeof(long) == 8)
typedef int di_t __attribute__((mode(DI)));
typedef int word_t __attribute__((mode(word)));
typedef unsigned uptr_t __attribute__((mode(pointer)));
_Static_assert(T((di_t)0) == (LP64 ? 2 : 3) && T((word_t)0) == (LP64 ? 2 : 1) && T((uptr_t)0) == (LP64 ? 7 : 6), "");
typedef float tf_t __attribute__((mode(TF)));
_Static_assert(T((tf_t)0) == 5, "TF");
