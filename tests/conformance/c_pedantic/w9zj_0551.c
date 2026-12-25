int my(const char *, ...) __attribute__((format(printf, u, 2))); void f(int *p) { my("%p", p); }
