#pragma GCC diagnostic ignored "-Wpedantic"
typedef struct t { int b; } t; int f(struct t *x, int y __attribute__((aligned(__builtin_types_compatible_p(struct t *, struct t *) * 8))));
