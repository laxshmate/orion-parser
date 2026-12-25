int printf(const char *, ...); void f(int *p) { __extension__ int x = printf("%p", p); printf("%p", p); }
