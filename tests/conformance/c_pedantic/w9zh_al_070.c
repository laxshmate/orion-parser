struct z { int a; } __attribute__((aligned((int)8.0))); int k[sizeof(struct z) == 8 ? 1 : -1];
