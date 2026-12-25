struct z { int x __attribute__((mode(DI))); }; int k[sizeof(struct z) == 8 ? 1 : -1];
