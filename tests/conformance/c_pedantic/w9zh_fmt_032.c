int printf(const char *, ...); void f(int *p) { const char *const s = "%p"; { printf(s, p); } }
