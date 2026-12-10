void use(int *);
int f6(void) { register int a[3] = {0}; return *(a + 1); }
struct S { int v[2]; };
