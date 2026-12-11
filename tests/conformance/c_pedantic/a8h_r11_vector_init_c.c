typedef int v4si __attribute__((vector_size(16)));
void f(v4si a) { v4si x = { a }; v4si y = { a, 1 }; }
