int f(float, int *); int f(a, b) float a; int *b; { return 0; } int h(void) { extern __typeof__(f) f; return 0; }
