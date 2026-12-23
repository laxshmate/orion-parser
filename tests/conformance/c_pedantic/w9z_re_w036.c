char *f(const char *, char); char *f(s, c) register char *s; register char c; { return s; } char *g(void) { return f("abc", 'b'); }
