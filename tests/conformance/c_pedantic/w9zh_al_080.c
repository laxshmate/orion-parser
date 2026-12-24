struct z { int a; } __attribute__((aligned(_Generic(0, int: 8, default: 4)))); int k[sizeof(struct z) == 8 ? 1 : -1];
