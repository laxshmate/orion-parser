struct z { int a; } __attribute__((aligned(16.0 > 3 ? 8 : 4))); int k[sizeof(struct z) == 8 ? 1 : -1];
