char a __attribute__((aligned(1 << 30), aligned(8))); int k[__alignof__(a) == 8 ? 1 : -1];
