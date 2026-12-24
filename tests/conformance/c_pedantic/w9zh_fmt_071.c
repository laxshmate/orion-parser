int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { printf("%-+ #05.3lp|%p", (void *)0, p); }
