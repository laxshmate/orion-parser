struct t { int b; }; int f(x, y) enum t *x; int y __attribute__((nonnull(_Generic((enum t *)0, enum t *: 8, default: 4)))); { return 0; }
