int printf(const char *, ...); int my(const char *, ...) __attribute__((format(printf, 1, 0))); void f(int *p) { my("%p", p); }
