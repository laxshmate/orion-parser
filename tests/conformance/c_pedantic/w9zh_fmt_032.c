int printf(const char *, ...); const char *const s[] = { "%p" }; void f(int *p) { printf(s[0], p); }
