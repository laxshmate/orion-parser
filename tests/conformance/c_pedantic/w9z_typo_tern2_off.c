int g(int); int gg(int, int); extern int x, *p, arr[4]; struct S { int a[4]; int b; };
int f(void) { return u ? __builtin_offsetof(struct S, a[v]) : 1; }
