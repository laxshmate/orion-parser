enum e { A = 8 }; void *f(int, int) __attribute__((alloc_size((enum e)1, sizeof(enum e) / 2)));
