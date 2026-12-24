enum { N = 8 }; struct z { int a; } __attribute__((aligned(1 << 3 | 0))); int k[sizeof(struct z) == 8 ? 1 : -1];
