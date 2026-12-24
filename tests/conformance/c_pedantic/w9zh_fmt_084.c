int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int c, int *p, void *q) { printf("%p", c ? p : q); }
