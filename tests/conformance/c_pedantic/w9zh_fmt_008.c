int printf(const char *, ...); int my(const char *, ...) __attribute__((format(strfmon, 1, 2))); void f(int *p) { my("%p", p); }
