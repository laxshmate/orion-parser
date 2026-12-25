enum e { A = 8 }; int f(x) int x __attribute__((aligned(sizeof(enum e)))); { return x; }
