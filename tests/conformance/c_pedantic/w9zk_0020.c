enum e { A = 8 }; void f(void) __attribute__((constructor((enum e)200)));
