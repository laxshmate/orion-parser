#define P(...) printf(__VA_ARGS__)
int printf(const char *, ...); void f(int *p) { P("%p", p); }
