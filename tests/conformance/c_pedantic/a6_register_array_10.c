void use(int *);
struct S { int v[2]; };
int f8(void) { register struct S s = {0}; int *p = s.v; return *p; }
