int printf(const char *, ...); void f(int *p) { switch (printf("%p", p), p) ; }
