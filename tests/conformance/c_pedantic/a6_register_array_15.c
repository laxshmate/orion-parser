void use(int *);
struct S { int v[2]; };
int f13(void) { register int a[3] = {0}; return (1, a)[0]; }
