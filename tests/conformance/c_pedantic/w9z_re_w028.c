int f(int); int f(a) int a; { return a; } _Static_assert(_Generic(f, int (*)(int, int): 1, default: 0), "");
