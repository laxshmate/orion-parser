int f(const char *); int f(a) char *a; { return *a; } int g(void) { return f(1, 2); }
