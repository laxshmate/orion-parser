typedef int v4si __attribute__((vector_size(16)));
void f(void) { v4si v = (v4si){1, 2, 3, 4, 5}; (void)v; }
