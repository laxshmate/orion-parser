int printf(const char *, ...); void f(int *p) { goto L; printf("%p", p); }
