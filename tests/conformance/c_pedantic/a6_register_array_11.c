void use(int *);
struct S { int v[2]; };
int f9(void) { register int a[3] = {0}; return (a)[1]; }
