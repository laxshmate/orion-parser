int printf(const char *, ...); void f(int *p) { static char s[] = "%p"; printf(s, p); }
