typedef int T;
f1(a, b) char *a; { return *a + b; }
int f2(a, b) T a; T b; { return a + b; }
f3(T x) { return x; }
f4(n) register n; { return n; }
static f5(void) { return f1("x", 2) + f3(1) + f4(2) + f2(1, 2); }
f6(a) T a; { return a; }
