struct z { int a; } __attribute__((aligned(sizeof(int)))); int k[_Alignof(struct z)];
