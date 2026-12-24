int printf(const char *, ...); void f(int *p) { for (const char *const s = "%p"; ; ) printf(s, p); }
