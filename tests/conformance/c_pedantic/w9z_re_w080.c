int f(char *restrict, float); int f(a, b) char *a; float b; { return *a; }
