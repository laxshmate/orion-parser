struct w { int q[4]; }; struct z { int a; } __attribute__((aligned(sizeof(struct w)))); int k[sizeof(struct z) == 16 ? 1 : -1];
