typedef int v4si __attribute__((vector_size(16)));
typedef float v8sf __attribute__((vector_size(32)));
v8sf f(v4si c) { return __builtin_convertvector(c, v8sf); }
