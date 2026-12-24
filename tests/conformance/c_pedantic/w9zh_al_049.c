enum { N = 4 }; typedef float V __attribute__((vector_size(sizeof(float) * N))); V a, b; int f(void) { return (a + b)[0]; }
