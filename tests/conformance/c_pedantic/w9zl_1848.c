#pragma GCC diagnostic ignored "-Wpedantic"
struct t { int b; }; int k = sizeof(int (*)(__typeof__(enum t) *, enum t *));
