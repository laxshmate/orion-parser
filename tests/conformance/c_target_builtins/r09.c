typedef signed char v16qi __attribute__((vector_size(16))); v16qi f(v16qi a, v16qi b){ return __builtin_neon_vextq_v(a, b, 15, 32); }
