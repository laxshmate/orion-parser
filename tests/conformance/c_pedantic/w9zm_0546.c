struct k { int m; int n[4]; }; int y; void h(void) { int xx[__builtin_offsetof(struct k, n[y])]; static int z[__builtin_offsetof(struct k, n[(1, 2)])]; }
