typedef int v4si __attribute__((vector_size(16)));
typedef int v2si __attribute__((vector_size(8)));
v2si f(v4si a, v4si b) { return __builtin_shufflevector(a, b, 0, -1); }
