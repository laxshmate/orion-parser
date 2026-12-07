int f(void); int g(int);
int k1(void) { if (({ int t = f(); t; })) return 1; return 0; }
int k2(void) { int s = 0; for (int i = 0, j = f(); i < j; i++) s += g(i); return s; }
int k3(int x) { switch (x) case 1: return f(); return 0; }
void k4(char *to, char *from, int count) { int n = (count + 7) / 8; switch (count % 8) { case 0: do { *to = *from++; case 7: *to = *from++; case 6: *to = *from++; case 5: *to = *from++; case 4: *to = *from++; case 3: *to = *from++; case 2: *to = *from++; case 1: *to = *from++; } while (--n > 0); } }
int k5(int x) { ; ; lab: ; if (x) goto lab; return 0; }
int k6(void) { static void *t[] = { &&a, &&b }; goto *t[f() & 1]; a: return 1; b: return 2; }
int k7(void) { do ; while (0); return 0; }
int k8(int x) { if (x == 1) return f(); else if (x == 2) return g(1); else if (x == 3) return g(2); else return 0; }
int k9(int x) { return x ? f() : g(x) ? 1 : 2; }
int k10(int x) { while (x--) for (;;) { if (x) break; } return 0; }
int k11(int x) { switch (x) { default: for (;;) { case 1: if (x) { case 2: return g(x); } } } }
