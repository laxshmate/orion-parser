#pragma clang diagnostic ignored "-Wformat"
int printf(const char *, ...); void f(int *p) { printf("%p", p); }
