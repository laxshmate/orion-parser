int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
void f(int *p) { printf("%p",
#pragma clang diagnostic ignored "-Wpedantic"
 p); }
