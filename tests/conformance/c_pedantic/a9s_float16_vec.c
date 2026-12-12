typedef _Float16 v4 __attribute__((vector_size(8)));
v4 a;
void f(void) { a + a; }
