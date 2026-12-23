int g(int); int gg(int, int); extern int x, *p, arr[4]; struct S { int a[4]; int b; };
const char *here = __NOPE__;
#if 1
_Static_assert(4 == 4 && __NOPE2__ == 18, "");
#endif
