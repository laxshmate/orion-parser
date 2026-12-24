struct w { int q[4]; } v; struct z { int a; } __attribute__((aligned(sizeof(v)))); int k[sizeof(struct z) == 16 ? 1 : -1];
