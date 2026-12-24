void f(void) { __extension__ ({ register int x[] __attribute__((vector_size(16))) = 1; }); }
