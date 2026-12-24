struct z { int a; } __attribute__((aligned((int)4))); int k[_Alignof(struct z)];
