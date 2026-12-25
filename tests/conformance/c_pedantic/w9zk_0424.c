enum e { A = 8 }; struct z { int x __attribute__((aligned(sizeof(enum e)))); }; struct z v;
