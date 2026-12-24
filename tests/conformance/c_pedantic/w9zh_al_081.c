struct z { int a; } __attribute__((aligned((1, 8)))); int k[sizeof(struct z) == 8 ? 1 : -1];
