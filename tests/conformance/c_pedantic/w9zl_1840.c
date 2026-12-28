#pragma GCC diagnostic ignored "-Wpedantic"
union t; typedef struct u { int q; } t; int f(x, y) struct t *x; int y __attribute__((aligned(_Alignof(enum t *)))); { return sizeof(union t); }
