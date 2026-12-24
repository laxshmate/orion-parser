void f(int n) { struct z { int a; } __attribute__((aligned(sizeof(n) * 2))); int k[sizeof(struct z) == 8 ? 1 : -1]; }
