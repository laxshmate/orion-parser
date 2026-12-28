#pragma GCC diagnostic ignored "-Wpedantic"
enum u { U0 = 4 }; struct t { enum u e; }; int f(union t *x[], __typeof__(struct t) *y, int z[(sizeof(enum t)) + 1]);
