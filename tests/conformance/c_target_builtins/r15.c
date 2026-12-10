typedef signed char v8qi __attribute__((vector_size(8))); v8qi f(v8qi a){ return __builtin_neon_vshr_n_v(a, 9, 0); }
