enum e { A = 8 }; void f(void) __attribute__((constructor(sizeof(enum e) + 200)));
