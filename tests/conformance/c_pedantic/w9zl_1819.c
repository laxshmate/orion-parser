#pragma GCC diagnostic ignored "-Wpedantic"
enum u { U0 = 4 }; struct t { enum u e; }; int f(struct t *x, int y __attribute__((vector_size(__builtin_offsetof(struct t, b) + 8))));
