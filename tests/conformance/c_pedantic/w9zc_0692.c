int f(char, ...); int f(a) char a; { return 0; } int h(void) { extern __typeof__(f) f; return 0; }
