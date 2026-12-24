int printf(const char *, ...); void f(int *p) { __typeof__(printf) *q = printf; q("%p", p); }
