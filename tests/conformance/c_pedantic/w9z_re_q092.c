int f(const char *); int f(a) char *a; { return *a; } int g(int *s) { return f(s); }
