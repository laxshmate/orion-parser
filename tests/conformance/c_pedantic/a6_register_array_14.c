void use(int *);
struct S { int v[2]; };
int f12(void) { register int a[3] = {0}; return _Generic(a, int *: 1, default: 0); }
