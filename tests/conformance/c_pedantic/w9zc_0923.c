int f(char); int f(a) char a; { return 0; } __typeof__(f) f; int (*p)(int, int) = f;
