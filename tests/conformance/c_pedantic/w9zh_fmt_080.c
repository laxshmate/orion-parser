int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { printf("%d %2$p", 1, p); }
