int f(int *p, __attribute__((format(printf, 1, 2))) int (*q)(const char *, ...)) { return q("%p", p); }
