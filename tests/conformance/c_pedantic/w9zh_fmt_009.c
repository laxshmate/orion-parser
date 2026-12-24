int printf(const char *, ...); void f(int *p, int (*printf)(const char *, ...)) { printf("%p", p); }
