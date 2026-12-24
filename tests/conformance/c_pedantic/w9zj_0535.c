int printf(const char *, ...); void f(int *p) { printf(__extension__ "%p" 5, p); }
