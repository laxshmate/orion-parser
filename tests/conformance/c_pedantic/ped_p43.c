int f(void) { return __builtin_offsetof(struct { int a[2]; }, a[1]); }
