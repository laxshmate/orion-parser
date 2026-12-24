struct w { char q[4]; }; struct z { int a; } __attribute__((aligned(__builtin_offsetof(struct w, q[2]) + 6))); int k[sizeof(struct z) == 8 ? 1 : -1];
