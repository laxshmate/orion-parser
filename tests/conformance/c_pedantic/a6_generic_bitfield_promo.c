struct S { unsigned a : 3; unsigned b : 31; unsigned long long c : 40; int d : 2; _Bool e : 1; };
_Static_assert(_Generic((struct S){0}.a + 0, int: 1, default: 0), "u:3 promotes to int");
_Static_assert(_Generic((struct S){0}.b + 0, int: 1, default: 0), "u:31 promotes to int");
_Static_assert(_Generic((struct S){0}.c + 0, unsigned long long: 1, default: 0), "ull:40 stays");
_Static_assert(_Generic((struct S){0}.e + 0, int: 1, default: 0), "bool");
int f(struct S *s) { return (s->a - 5 < 0) + (s->d * 2); }
