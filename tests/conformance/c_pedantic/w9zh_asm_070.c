enum { N = 8 }; struct z { int a; } __attribute__((aligned(N))); int k[_Alignof(struct z)];
