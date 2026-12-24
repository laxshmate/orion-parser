enum z { A } __attribute__((aligned(8))); int k[__alignof__(enum z) == 8 ? 1 : -1]; int l[sizeof(enum z) == 4 ? 1 : -1];
