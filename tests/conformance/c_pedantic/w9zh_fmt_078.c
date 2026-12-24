int printf(const char *, ...); const char *s = "%p"; void f(int *p) { printf(s, p); }
