int f(void); int g(void); int h(void); int k(void);
int e1(int a, int b, int c) { return a ?: b ?: c; }
int e2(void) { return f() ?: g(); }
int e3(void) { return (f() ?: 0) ? h() : k(); }
int e4(void) { return ({ int t = f(); if (t) t++; t; }) ?: g(); }
int e5(int a) { return (a = f()) ?: (a = g()) ?: h(); }
int e6(void) { return f() ?: g() ?: h() ?: k(); }
int e7(void) { return (f() ?: g()) ?: (h() ?: k()); }
int e8(void) { int x = f() ? : g(); return x; }
int e9(int a) { switch (a) { case 0 ?: 2: return f(); } int arr[3] = { [1 ?: 0] = g() }; return arr[1]; }
int e10(void) { for (int i = f() ?: 1; i ?: 0; i--) if (g() ?: h()) return 1; return 0; }
