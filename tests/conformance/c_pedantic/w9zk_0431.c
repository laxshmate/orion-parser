enum e { A = 8 }; void *f(int) __attribute__((alloc_size((enum e)1)));
