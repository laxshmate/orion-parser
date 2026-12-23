int f(const char *); int f(a) char *a; { return *a; } int g(const char *s) { return f(s); }
