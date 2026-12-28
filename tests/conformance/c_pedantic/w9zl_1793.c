#pragma GCC diagnostic ignored "-Wpedantic"
enum u { U0 = 4 }; struct t { enum u e; }; int *f(int *a, int *b) __attribute__((aligned(_Generic(L"struct t", default: 8)), unused));
