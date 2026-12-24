char a __attribute__((aligned(1 << 30))); int k[__alignof__(a) == 1 ? 1 : -1];
