int printf(const char *, ...); const char s[] = "x%p"; void f(int *p) { printf(s + 1, p); }
