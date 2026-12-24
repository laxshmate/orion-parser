int printf(const char *, ...); __attribute__((format(printf, 1, 2))) int my(const char *, ...); int my(const char *s, ...) { return 0; } void f(int *p) { my("%p", p); }
