int f(a, b) int a; __attribute__((vector_size(16))) int b; { return sizeof(b) == 16 ? a : 0; }
