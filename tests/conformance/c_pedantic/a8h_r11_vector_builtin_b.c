typedef float v4sf __attribute__((vector_size(16)));
v4sf f(int c) { return __builtin_convertvector(c, v4sf); }
