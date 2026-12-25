extern int printf(const char *__restrict __format, ...); void f(int *p) { printf("%d %p", 1, (void *)p); }
