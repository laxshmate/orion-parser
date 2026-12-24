#define P(x) printf("%p", x)
int printf(const char *, ...); void f(int *p) { P(p); }
