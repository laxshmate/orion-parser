struct t; int *f(int a, int b) __attribute__((nonnull(_Generic((enum t *)0, enum t *: 8, default: 4))));
