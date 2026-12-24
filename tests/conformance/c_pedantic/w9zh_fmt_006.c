int printf(const char *, ...); const char s[2][3] = { "%d", "%p" }; void f(int *p) { printf(s[1], p); }
