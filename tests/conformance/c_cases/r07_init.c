int f(void); int g(void); int h(void);
struct P { int x, y; }; struct Q { struct P p[2]; int n; }; union U { int i; float fl; };
void i1(void) { int a[8] = { f(), g() }; (void)a; }
void i2(void) { struct Q q[2] = { { { {f(), g()}, {h(), 1} }, 2 }, [1].n = f() }; (void)q; }
void i3(void) { char s[10] = "ab"; char t[] = {"cd"}; (void)s; (void)t; }
void i4(void) { int a[3] = { [2] = f(), [0] = g() }; (void)a; }
void i5(void) { int a[3] = { [0] = f(), [0] = g() }; (void)a; }
void i6(void) { int a[4] = { [0 ... 3] = f() }; (void)a; }
void i7(void) { int *p = (int[]){ f(), ((int[]){ g() })[0] }; (void)p; }
void i8(void) { union U u = { .fl = 1.0f }; union U v = { .i = f() }; (void)u; (void)v; }
void i9(void) { int a[2] = { ({ int t = f(); if (t) t = 2; t; }), g() }; (void)a; }
void i10(void) { struct P p = { .y = f(), .x = g() }; (void)p; }
void i11(void) { struct P p = { .x = f(), .y = g() }; (void)p; }
void i12(void) { struct P p = { .y = f(), g() }; (void)p; }
void i13(void) { int a[2] = { f(), g(), h() }; (void)a; }
void i14(void) { struct P p = { f(), g(), h() }; (void)p; }
void i15(void) { int a[2][2] = { f(), g(), h() }; (void)a; }
void i16(void) { struct Q q = { .n = f(), .p[1].y = g() }; (void)q; }
