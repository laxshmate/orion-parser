int b __attribute__((aligned(_Generic(1L, long: 8, default: 3)))); int k[_Alignof(b) == 8 ? 1 : -1];
