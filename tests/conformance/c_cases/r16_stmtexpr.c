int f(void);
unsigned long t1(void) { return sizeof(({ if (f()) 1; 2; })); }
void t2(int n) { int a[({ int t = f(); for (;t;) t--; n; })]; (void)a; }
int t3(void) { for (int i = ({ int k = 0; while (k < 3) k++; k; }); i; i--) f(); return 0; }
int t4(void) { return ({ int r; switch (f()) { case 1: r = 2; break; default: r = 3; } r; }); }
