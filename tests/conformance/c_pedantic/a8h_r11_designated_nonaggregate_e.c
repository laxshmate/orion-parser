typedef int v4si __attribute__((vector_size(16)));
void f(void) { v4si y = (v4si){ [0] = 1 }; }
