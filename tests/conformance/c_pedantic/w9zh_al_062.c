int a __attribute__((aligned(1 << 29))); int k[__alignof__(a) == 4 ? 1 : -1];
