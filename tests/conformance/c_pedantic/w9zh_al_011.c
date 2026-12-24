typedef int T __attribute__((aligned(sizeof(double)))); struct z { T a; }; int k[sizeof(struct z) == 8 ? 1 : -1];
