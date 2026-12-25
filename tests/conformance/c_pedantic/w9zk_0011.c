enum e { A = 8 }; int f(int x[sizeof(enum e)]) __attribute__((aligned(sizeof(enum e))));
