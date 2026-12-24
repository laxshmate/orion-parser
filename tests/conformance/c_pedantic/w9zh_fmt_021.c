int printf(const char *, ...); void f(int *p) { const unsigned char s[] = "%p"; printf((char *)s, p); }
