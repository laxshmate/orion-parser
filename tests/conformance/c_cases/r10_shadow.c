int f(int); int g(int);
int s1(int f) { return f + g(f); }
int s2(void) { int (*g)(int) = f; return g(1); }
int s3(void) { enum { f = 3 }; return f + g(1); }
int s4(void) { goto f; f: return f(1); }
int s5(void) { struct f { int a; } v = {1}; return f(v.a); }
int s6(void) { typedef int g; g v = 2; return f(v); }
int s7(void) { int f = 1; { extern int f(int); return f(2); } }
int gv;
int s8(void) { { extern int gv; gv = 1; } return gv; }
int s9(void) { int r = 0; { extern int g(int); r = g(1); } return g(2) + r; }
int s10(void) { { extern int later2(int); } return later2(1); }
int s11(void) { int g = 0; { extern int g(int); return g(5); } }
