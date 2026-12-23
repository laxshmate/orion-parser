typedef int V __attribute__((vector_size(16)));
int f(a) V a; { return a[0]; }
int g(void) { V v = {1}; return f(v); }
