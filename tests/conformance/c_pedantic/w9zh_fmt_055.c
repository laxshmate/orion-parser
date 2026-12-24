int printf(const char *, ...); typedef int (*F)(const char *, ...) __attribute__((format(printf, 1, 2))); void f(int *p, F q) { q("%p", p); }
