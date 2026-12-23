int g(int); int gg(int, int); extern int x, *p, arr[4]; struct S { int a[4]; int b; };
int f(void) { return _Generic(1, int: u, default: (v)); }
