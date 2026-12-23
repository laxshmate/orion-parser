void g(); f(a) __attribute__((vector_size(16))) int a; { g(a); return 0; }
