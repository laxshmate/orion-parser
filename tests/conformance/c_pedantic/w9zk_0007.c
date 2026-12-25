enum e { A = 8 }; void f(void) { enum e { B = 4 }; int x __attribute__((aligned(sizeof(enum e)))); }
