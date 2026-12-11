typedef int v4si __attribute__((vector_size(16)));
typedef float v4sf __attribute__((vector_size(16)));
v4si f(v4si a, v4sf b) { return __builtin_shufflevector(a, b, 0, 1, 2, 3); }
