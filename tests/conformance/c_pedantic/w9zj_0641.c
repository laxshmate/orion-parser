struct z { int a __attribute__((mode(DI))); int b[2] __attribute__((mode(DI))); }; int k[sizeof(struct z)];
