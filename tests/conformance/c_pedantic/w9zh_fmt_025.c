int printf(const char *, ...); void f(int *p, int c) { printf("%p" ?: "%d", p); }
