struct z { char c; int q __attribute__((aligned(16))); }; int x[sizeof(struct { char c; int q __attribute__((aligned(16))); })];
