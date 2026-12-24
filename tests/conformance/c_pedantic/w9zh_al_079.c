struct z { int a __attribute__((aligned(1 << 28))); }; int k[sizeof(struct z) == 1 << 28 ? 1 : -1];
