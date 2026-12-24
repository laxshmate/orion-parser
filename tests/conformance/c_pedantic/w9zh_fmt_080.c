#pragma GCC diagnostic error "-Wformat-pedantic"
int printf(const char *, ...); void f(int *p, const char *q) { printf(q ?: "%p", p); printf("%p" ?: q, p); }
