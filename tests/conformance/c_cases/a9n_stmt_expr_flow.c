// CLANG-FLAGS: -fgnu-keywords
/* audit9 N (D9): a statement expression in an arm of ?:, on the right of && / ||, in loop conditions, nested. */
int d(void); void u(int); int c(void);
int t1(int p) { int x = d(); p ? ({ x = d(); 0; }) : 1; u(x); return 0; }
int t2(int p, int q) { int x = d(); p && ({ x = d(); 1; }); q || ({ x = d(); 0; }); u(x); return 0; }
int t3(int p, int q) { int x = d(); p ? ({ q ? ({ x = d(); 0; }) : 0; u(x); 0; }) : 0; u(x); return 0; }
int t4(int p) { int x = d(); while (({ u(x); p; }) && ({ x = d(); c(); })) c(); u(x); return 0; }
int t5(int p) {
  int x = d();
  for (int i = 0; p ? ({ x = d(); i < 3; }) : 0; i += ({ u(x); 1; }))
    c();
  return x;
}
int t6(int p) { int x = d(); p ? ({ if (c()) return 0; x = d(); 0; }) : 1; u(x); return 0; }
int t7(int p) { int x = d(); (p || ({ c(); 1 ?: 0; })) ? c() : (x = d()); u(x); return 0; }
int t8(int p) { int x = d(); (p || ({ int k = 1; c(); 1; })) ? c() : (x = d()); u(x); return 0; }
