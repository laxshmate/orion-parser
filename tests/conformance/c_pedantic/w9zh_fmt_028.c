int printf(const char *, ...); void f(int *p) { static const char s[] = "%p"; printf(s, p); }
