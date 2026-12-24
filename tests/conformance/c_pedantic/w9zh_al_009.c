struct z { int a; } __attribute__((aligned(sizeof("abcdefg")))); int k[sizeof(struct z) == 8 ? 1 : -1];
