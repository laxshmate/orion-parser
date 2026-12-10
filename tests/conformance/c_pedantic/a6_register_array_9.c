void use(int *);
struct S { int v[2]; };
int f7(void) { register struct S s = {0}; return s.v[1]; }
