typedef int v2si __attribute__((vector_size(8))); void f(const int *p, v2si v){ __builtin_neon_vst1_v(p, v, 2); }
