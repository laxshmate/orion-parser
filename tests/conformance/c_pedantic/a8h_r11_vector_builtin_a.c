typedef int v4si __attribute__((vector_size(16)));
typedef float v4sf __attribute__((vector_size(16)));
v4sf f(v4si c) { return __builtin_convertvector(c, v4sf); }
