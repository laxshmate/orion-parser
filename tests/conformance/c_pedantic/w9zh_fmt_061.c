int printf(const char *, ...); void f(int *p) { printf(("%d%p" + 3) - 1, p); }
