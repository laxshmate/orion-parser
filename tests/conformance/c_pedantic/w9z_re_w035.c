char *f(const char *, int); char *f(s, c) register char *s; register int c; { while (*s && *s != c) s++; return s; } char *g(void) { return f("abc", 'b'); }
