struct z { int a; } __attribute__((aligned(sizeof(void *) * 2))); int k[sizeof(struct z)];
