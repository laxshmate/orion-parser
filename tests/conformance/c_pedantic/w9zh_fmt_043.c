int printf(const char *, ...); typedef const char T[]; T s = "%p"; void f(int *p) { printf(s, p); }
