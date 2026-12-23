#pragma clang diagnostic ignored "-Wformat-pedantic"
int printf(const char *, ...); void f(int *p) { printf("%p", p); }
