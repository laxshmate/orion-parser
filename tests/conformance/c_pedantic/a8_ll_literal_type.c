_Static_assert(_Generic(1LL, long long: 1, default: 0), "LL");
_Static_assert(_Generic(1ULL, unsigned long long: 1, default: 0), "ULL");
_Static_assert(_Generic(1ll + 1ll, long long: 1, default: 0), "sum");
_Static_assert(_Generic(9223372036854775807, long: 1, default: 0), "long");
