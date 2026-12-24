int printf(const char *, ...); int scanf(const char *, ...); int sscanf(const char *, const char *, ...);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wpedantic"
void f(int *p) { printf("%p", p); }
#pragma clang diagnostic pop
void g(int *p) { printf("%p", p); }
