int printf(const char *, ...); int my(const char *, ...) __attribute__((format(scanf, 1, 2))); void f(int **p) { my("%p", p); }
