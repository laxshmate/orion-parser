void pr(int, const char *, ...) __attribute__((format(__printf__, 2, 3))); void pr(int, const char *, ...); void f(int *p) { pr(1, "%p", p); }
