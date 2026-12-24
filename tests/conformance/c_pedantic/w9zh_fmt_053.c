extern int printf(const char *s, ...); extern int printf(const char *s, ...) __attribute__((format(printf, 1, 2))); void f(int *p) { printf("%p", p); }
