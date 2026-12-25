int x[sizeof(struct { char c; int q __attribute__((aligned(8 ?: 4))); })];
