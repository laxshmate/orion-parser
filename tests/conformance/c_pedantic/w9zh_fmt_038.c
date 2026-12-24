int printf(const char *, ...); void f(int *p) { const char s[] = {("%p")}; printf(s, p); }
