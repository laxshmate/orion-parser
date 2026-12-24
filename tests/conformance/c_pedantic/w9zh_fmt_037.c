int printf(const char *, ...); int my(const char *, ...); __attribute__((format(printf, 1, 2))) int my(const char *, ...); void f(int *p) { my("%p", p); }
