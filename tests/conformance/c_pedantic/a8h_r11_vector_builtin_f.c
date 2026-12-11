typedef int v4si __attribute__((vector_size(16)));
v4si f(v4si a, v4si b) { return __builtin_shufflevector(a, b, 0, 5, 2, 7); }
