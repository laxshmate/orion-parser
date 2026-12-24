int printf(const char *, ...); void f(int *p) { const char s[5] = "%p"; printf(s + 1, p); }
