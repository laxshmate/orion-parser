int f(a) const int a __attribute__((vector_size(16))); { a[0] = 1; return a[0]; }
