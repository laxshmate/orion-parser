int f(a) __typeof__(int) a __attribute__((vector_size(16))); { return a[0]; }
