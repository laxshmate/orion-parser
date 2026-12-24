int printf(const char *, ...); void f(int *p) { static int a = printf("%p", p); }
