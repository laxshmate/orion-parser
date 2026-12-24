int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { printf("%*2$p", p, 3); }
