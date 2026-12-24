struct z { int a; } __attribute__((aligned((unsigned long)8))); int k[_Alignof(struct z)];
