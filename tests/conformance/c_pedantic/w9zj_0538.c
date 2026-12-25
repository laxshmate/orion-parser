int printf(const char *, ...); void f(int *p) { if (printf("%p", p) == p) ; }
