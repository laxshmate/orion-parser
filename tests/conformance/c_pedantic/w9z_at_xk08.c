typedef int V __attribute__((vector_size(16))); f(a) V a; { return a[0]; }
