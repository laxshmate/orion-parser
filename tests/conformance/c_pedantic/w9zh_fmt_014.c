int printf(const char *, ...); enum e { A }; void f(int *p, enum e b) { printf("%*d%p", b, 1, p); }
