typedef signed char v8qi __attribute__((vector_size(8))); v8qi f(const signed char *p){ return __builtin_neon_vld1_v(p, 0); }
