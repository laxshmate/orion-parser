static int f(char *); int g(void) { return f("x"); } static int f(a) const char *a; { return *a; } int h(void) { return f("x"); }
