struct z { int a; } __attribute__((aligned(0))); int k[sizeof(struct z) == 4 ? 1 : -1];
