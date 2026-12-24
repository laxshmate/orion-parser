int printf(const char *, ...); int my(const char *, int *, ...) __attribute__((format(printf, 1, 3))); void f(int *p) { my("%p", p, p); }
