int f(a) int a __attribute__((vector_size(16))); { return a[0]; }
int g(void) { int v __attribute__((vector_size(16))) = {1}; return f(v); }
