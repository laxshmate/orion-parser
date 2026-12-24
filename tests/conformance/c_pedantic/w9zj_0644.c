void f(void) { __attribute__((vector_size(16))) int a, b = { 1 }; a = b + a; }
