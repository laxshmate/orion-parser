#pragma GCC diagnostic ignored "-Wpedantic"
struct t { int b; }; int f(_Atomic(union t) *x); struct t *g;
