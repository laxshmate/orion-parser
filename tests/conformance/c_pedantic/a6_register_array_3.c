void use(int *);
int f2(void) { register int a[3] = {0}; int *p = a; return *p; }
struct S { int v[2]; };
