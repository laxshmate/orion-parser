int printf(const char *, ...); void f(int *p, int c) { printf(c ? "%p" : "%d", p); }
