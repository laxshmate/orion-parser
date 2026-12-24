int dprintf(int, const char *, ...); void f(int *p, char *q) { dprintf(1, "%p", p); }
