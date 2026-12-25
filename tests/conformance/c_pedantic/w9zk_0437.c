struct s { int a; }; int x[sizeof(struct { char c; int q __attribute__((aligned(sizeof(struct s)))); })];
