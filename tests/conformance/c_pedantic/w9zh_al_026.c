struct z { int a; } __attribute__((aligned(__builtin_ctz(256)))); int k[sizeof(struct z) == 8 ? 1 : -1];
