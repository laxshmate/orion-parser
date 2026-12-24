struct z { int a; } __attribute__((aligned((char)4))); int k[_Alignof(struct z)];
