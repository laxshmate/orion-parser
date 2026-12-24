int printf(const char *, ...); void f(int *p, int c) { printf(c ? 0 : "%p", p); }
