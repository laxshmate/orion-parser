__extension__ union { struct { int a, b; }; long long c; } u; int f(void) { return u.a; }
