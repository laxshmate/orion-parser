void f(void) { const int n = 8; struct z { int a; } __attribute__((aligned(n))); int k[sizeof(struct z)]; }
