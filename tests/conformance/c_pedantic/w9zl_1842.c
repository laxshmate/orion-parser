#pragma GCC diagnostic ignored "-Wpedantic"
typedef enum t { A0 = 8 } t; int f(_Atomic(enum t) *x, struct t *) { return 0; }
