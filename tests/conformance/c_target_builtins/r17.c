typedef int v4si __attribute__((vector_size(16))); v4si f(v4si a){ return __builtin_neon_vshrq_n_v(a, 33, 34); }
