typedef int v4si __attribute__((vector_size(16))); v4si f(v4si a, int n){ return __builtin_neon_vshrq_n_v(a, n, 34); }
