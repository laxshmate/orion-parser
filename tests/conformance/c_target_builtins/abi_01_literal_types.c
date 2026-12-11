/* audit8 R3: integer literal types per target (C17 6.4.4.1; ILP32: 2147483648 is long long) */
#define T(x) _Generic((x), int: 1, unsigned: 2, long: 3, unsigned long: 4, long long: 5, unsigned long long: 6, default: 9)
#define LP64 (sizeof(long) == 8)
_Static_assert(T(1LL) == 5 && T(1ULL) == 6 && T(1ll + 1ll) == 5, "long long suffix");
_Static_assert(T(2147483648) == (LP64 ? 3 : 5), "unsuffixed decimal");
_Static_assert(T(0x80000000) == 2 && T(0x100000000) == (LP64 ? 3 : 5), "hexadecimal");
_Static_assert(T(4294967296u) == (LP64 ? 4 : 6) && T(-2147483648) == (LP64 ? 3 : 5), "unsigned and negated");
_Static_assert(sizeof(1LL) == 8 && sizeof(2147483648) == 8 && sizeof(0x8000000000000000) == 8, "sizes");
_Static_assert(T(sizeof(int)) == (LP64 ? 4 : 2) && T((char *)0 - (char *)0) == (LP64 ? 3 : 1), "size_t, ptrdiff_t");
