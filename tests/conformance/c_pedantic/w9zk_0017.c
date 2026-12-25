enum e { A = 8 }; int f(int x __attribute__((aligned(sizeof(enum e)))), enum e y) { return x; }
