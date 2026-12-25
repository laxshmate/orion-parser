int printf(const char *, ...); void f(int *p) { __extension__ printf("%p", p); printf("%p", p); }
