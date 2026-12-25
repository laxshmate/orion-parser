int printf(const char *, ...); void f(int *p) { printf("%1$d%2$p%1$.*1$p", 1, p); }
