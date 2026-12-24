int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
#pragma clang diagnostic error "-Wformat-pedantic"
void f(int *p) { printf("%p", p); }
