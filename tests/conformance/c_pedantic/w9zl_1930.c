#pragma clang diagnostic error "-Wpedantic"
enum u { U0 = 4 }; struct t { enum u e; }; void h(void) { int f(struct t (*x)[2], int (*y)(enum t *p, enum t *r)); }
