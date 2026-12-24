struct z { int a; } __attribute__((aligned((8)))); int k[_Alignof(struct z)];
