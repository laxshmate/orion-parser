void use(int *);
struct S { int v[2]; };
int f11(void) { register int a[3] = {0}; __typeof__(a) b; return b[0]; }
