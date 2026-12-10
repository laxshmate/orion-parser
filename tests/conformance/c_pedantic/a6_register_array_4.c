void use(int *);
int f3(void) { register int a[3] = {0}; use(a); return 0; }
struct S { int v[2]; };
