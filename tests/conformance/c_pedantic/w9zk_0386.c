enum e { N = 8 }; void f(void) { int x __attribute__((aligned(sizeof(enum e)))); }
