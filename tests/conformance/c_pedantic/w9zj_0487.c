void f(void) { register int x[] __attribute__((vector_size(sizeof(int) * 4))) = 1; }
