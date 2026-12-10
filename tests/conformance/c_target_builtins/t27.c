typedef signed char v8qi __attribute__((vector_size(8))); v8qi f(int x){ return __builtin_neon_vld1_v(x, 0); }
