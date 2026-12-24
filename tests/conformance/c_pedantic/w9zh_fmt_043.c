int printf(const char *, ...); void f(int *p, int (*pf)(const char *, ...) __attribute__((format(printf, 1, 2)))) { pf("%p", p); }
