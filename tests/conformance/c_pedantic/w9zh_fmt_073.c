int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int c, int *p, void *q) { printf("%p", p++); printf("%p", p + 1); }
