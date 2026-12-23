int f(char *); int f(a) const char *a; { return *a; } int (*p)(const char *) = f;
