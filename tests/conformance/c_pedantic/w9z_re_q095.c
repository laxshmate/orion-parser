int f(const char *); int f(a) char *a; { return *a; } int (*p)(const char *) = f;
