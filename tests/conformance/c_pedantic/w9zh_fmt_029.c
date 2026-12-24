int printf(const char *, ...); const char s[] = "%p"; const char *const t = s; void f(int *p) { printf(t, p); }
