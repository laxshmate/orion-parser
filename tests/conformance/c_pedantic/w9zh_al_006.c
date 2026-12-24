typedef int T __attribute__((aligned(1 << 30))); int k[__alignof__(T) == 1 << 30 ? 1 : -1];
