struct z { int a; } __attribute__((aligned(__builtin_constant_p(1) * 8))); int k[sizeof(struct z) == 8 ? 1 : -1];
