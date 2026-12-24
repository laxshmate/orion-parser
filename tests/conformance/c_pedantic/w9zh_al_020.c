struct z { int a : 3 __attribute__((aligned(sizeof(double)))); int b : 3; }; int k[sizeof(struct z) == 8 ? 1 : -1];
