#pragma clang diagnostic error "-Wpedantic"
extern struct t *gp; int f(x, y) enum t { A = 8, Z = 1 } *x; int y __attribute__((alloc_align(_Generic((enum t *)0, enum t *: 8, default: 4)))); { return 0; }
