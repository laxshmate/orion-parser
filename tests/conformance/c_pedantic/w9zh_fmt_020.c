#define F "%p"
int printf(const char *, ...); void f(int *p) { printf(F "\
", p); }
