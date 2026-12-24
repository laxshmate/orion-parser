struct z { int a; } __attribute__((aligned(_Alignof(double)))); int k[sizeof(struct z)];
