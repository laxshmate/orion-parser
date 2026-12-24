int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
#pragma clang diagnostic ignored "-Wformat"
void f(int *p) { printf("%p", p); }
