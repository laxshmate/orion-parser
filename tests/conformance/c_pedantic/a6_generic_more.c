struct S { unsigned a : 3; unsigned b : 32; unsigned long long c : 40; int d : 2; _Bool e : 1; };
int c;
_Static_assert(_Generic((struct S){0}.b + 0, unsigned: 1, default: 0), "u:32 stays unsigned");
_Static_assert(_Generic(-(struct S){0}.a, int: 1, default: 0), "");
_Static_assert(_Generic(-1.0f, float: 1, default: 0), "");
_Static_assert(_Generic(c ? (void *)0 : (int *)0, int *: 1, default: 0), "");
_Static_assert(_Generic(c ? (void *)1 : (int *)0, void *: 1, default: 0), "");
_Static_assert(_Generic((struct S){0}.c + 0, unsigned long long: 1, default: 0), "");
enum { K = _Generic(c, int: 5, default: 0) };
_Static_assert(K == 5, "");
int f(int x) { switch (x) { case _Generic(c, long: 1, int: 2): return 1; } return 0; }
