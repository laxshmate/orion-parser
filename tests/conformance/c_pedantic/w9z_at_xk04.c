f(a, b) __attribute__((vector_size(16))) int a, b; { return a[0] + b[0]; }
