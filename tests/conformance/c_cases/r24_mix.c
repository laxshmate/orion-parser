enum { E0, E1, E2 };
int f(void); int g(void);
int m1(int x) { switch (x) { case 3 ... 1: return f(); } return 0; }
void m2(void) { int a[3] = { [E1] = f(), [E2] = g() }; (void)a; }
void m3(void) { int a[3] = { [E2 - 1] = f() }; (void)a; }
void m4(void) { int a[3] = { [1] = f() }; (void)a; }
void m5(void) { int a[3] = { [0] = f(), g() }; (void)a; }
#define CAT(a,b) a##b
int m6(int x) { return CAT(un, known)(x) ?: CAT(un, known)(0); }
m7(a) { switch (a) { case 1 ... 2: return a ?: impl2(a); default: return 0; } }
int m8(void) { return __builtin_choose_expr(sizeof(int) == 4, f, g)(); }
