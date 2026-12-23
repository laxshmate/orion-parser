int f(a, b) int a; __attribute__((vector_size(16))) int b; { return b[0] + a; }
