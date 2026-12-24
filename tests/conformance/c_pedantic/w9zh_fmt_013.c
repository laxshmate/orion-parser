int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p, char *q, void *v, const void *c, const int *k) { printf("%p%p", v, c); printf("%p", 0); printf("%p", (void *)p); printf("%s", q); }
