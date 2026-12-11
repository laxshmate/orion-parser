typedef int v4si __attribute__((vector_size(16)));
v4si f(v4si a, v4si b) { return __builtin_convertvector(a, v4si) + __builtin_convertvector(b, struct Q); }
