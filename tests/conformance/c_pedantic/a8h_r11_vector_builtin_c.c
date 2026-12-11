typedef int v4si __attribute__((vector_size(16)));
int f(v4si c) { return __builtin_convertvector(c, int); }
