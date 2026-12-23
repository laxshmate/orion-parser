int f(a) int a __attribute__((vector_size(16))); { _Static_assert(sizeof(a) == 16, ""); return 0; }
