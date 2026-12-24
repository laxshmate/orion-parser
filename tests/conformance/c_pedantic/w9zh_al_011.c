struct z { int a; } __attribute__((aligned(sizeof(void *) == 8 ? 16 : 8))); int k[sizeof(struct z)];
