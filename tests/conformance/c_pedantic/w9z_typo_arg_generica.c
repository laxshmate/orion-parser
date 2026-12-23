int g(int); int gg(int, int); extern int x, *p, arr[4]; struct S { int a[4]; int b; };
void f(void) { gg(u, _Generic(1, int: v)); }
