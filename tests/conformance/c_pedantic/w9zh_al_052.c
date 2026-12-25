void f(void) { enum { N = 8 }; struct z { int a; } __attribute__((aligned(N))); int k[sizeof(struct z) == 8 ? 1 : -1]; }
