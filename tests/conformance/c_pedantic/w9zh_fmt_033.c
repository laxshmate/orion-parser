int printf(const char *, ...); int my(const char *, const char *, ...) __attribute__((format(printf, 1, 3), format(printf, 2, 3))); void f(int *p) { my("%d", "%p", p); }
