void f(void) { enum e { N = 8 }; int x __attribute__((aligned(sizeof(enum e)))); }
