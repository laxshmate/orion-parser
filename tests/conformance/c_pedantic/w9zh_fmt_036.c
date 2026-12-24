int printf(const char *, ...); void f(int *p) { __typeof__(printf("%p", p)) x; }
