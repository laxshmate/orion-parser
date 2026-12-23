void pr(int, const char *, ...) __attribute__((format(printf, 2, 0))); void f(int *p) { pr(1, "%p", p); }
