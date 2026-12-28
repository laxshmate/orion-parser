typedef enum t { A0 = 8 } t; int *f(int a, int b) __attribute__((nonnull((enum t)8)));
