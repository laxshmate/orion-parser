int my(const char *, const char *, ...) __attribute__((format(printf, 2, 3))); int f(int *p) { return my("%p", "%p", p); }
