int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { printf(1 ? "%p" : "%d", p); }
