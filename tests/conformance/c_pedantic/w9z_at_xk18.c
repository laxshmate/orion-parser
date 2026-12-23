f(a) __attribute__((vector_size(16), aligned(64))) int a; { return a[0]; }
