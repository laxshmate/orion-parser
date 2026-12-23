int f(a) int *a; { return *a; } int g(const int *p) { return f(p); }
