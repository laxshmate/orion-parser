int a1(void) { return later(1) + later(2); }
int later(int x) { return x; }
int a3(void) { { blk(); } return blk(); }
#define CALLM(x) viamacro(x)
int a4(void) { return CALLM(3) + CALLM(a1()); }
int a5(void) { int r = undeclared_fn(a1()); return r; }
void a6(void) { { inner(); } }
void a7(void) { int inner = 1; (void)inner; }
void a9(void) { zz(); { extern int zz(void); zz(); } }
