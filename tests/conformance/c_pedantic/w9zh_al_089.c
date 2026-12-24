int a __attribute__((aligned(1 << 28))); int k[__alignof__(a) == 1 << 28 ? 1 : -1];
