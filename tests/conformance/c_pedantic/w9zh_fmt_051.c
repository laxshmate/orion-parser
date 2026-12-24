int printf(const char *, ...); typedef struct { const char s[4]; } T; void f(int *p) { const T t = {"%p"}; printf(t.s, p); }
