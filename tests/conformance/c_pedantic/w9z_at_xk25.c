f(a, b) __attribute__((vector_size(16))) int a; __attribute__((vector_size(16))) float b; { a = b; return 0; }
