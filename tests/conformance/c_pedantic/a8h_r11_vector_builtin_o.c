typedef int v4si __attribute__((vector_size(16)));
void f(v4si a) { (void)__builtin_convertvector(a); }
