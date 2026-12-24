int (*a[2])(const char *, ...) __attribute__((format(printf, 1, 2))); void f(int *p) { a[0]("%p", p); }
