f(a, b) int a, __attribute__((vector_size(16))) b; { return b[0] + a; }
