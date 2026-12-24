int printf(const char *, ...); void f(int *p) { static const char s[] = {'%', 'p', 0}; printf(s, p); }
