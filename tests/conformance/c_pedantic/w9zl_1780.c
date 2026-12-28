#pragma GCC diagnostic ignored "-Wpedantic"
union t { int c; long d; }; int *f(int *a, int *b) __attribute__((vector_size(sizeof(enum t const *))));
