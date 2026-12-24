int printf(const char *, ...); int my(const char *, ...) __attribute__((format(os_log, 1, 2))); void f(int *p) { my("%p", p); }
