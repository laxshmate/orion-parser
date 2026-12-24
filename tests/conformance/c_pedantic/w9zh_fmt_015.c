#pragma GCC diagnostic error "-Wpedantic"
void printf(const char *, ...); void f(int *p, int c) { printf("%p", p); }
