int f(void) __attribute__((alias("g"))); int f(void) { return 0; }
