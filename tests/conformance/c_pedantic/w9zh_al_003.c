int b __attribute__((aligned(sizeof("a" "bc")))); int k[_Alignof(b) == 4 ? 1 : -1];
