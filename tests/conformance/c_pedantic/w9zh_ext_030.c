void f(void *p) { __builtin_offsetof(struct { int a[3]; }, a[(*p, 1)]); }
