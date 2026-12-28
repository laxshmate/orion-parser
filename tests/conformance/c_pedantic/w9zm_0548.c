int printf(const char *, ...); int scanf(const char *, ...); const char *q; int *p; char *c;

void h(void) { printf("%[tt,a]p%p", q, q); }
