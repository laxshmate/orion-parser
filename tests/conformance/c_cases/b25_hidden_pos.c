int f(void), g(void);
void p1(int a[sizeof(f())]) { (void)a; }
void p2(int n, int a[static sizeof(g())]) { (void)a; }
int t(int v) {
  enum { E = sizeof(f()) };
  switch (v) { case sizeof(g()) + 10: return 1; case E: return 2; }
  int r = _Generic(f(), int: 1, default: 2);
  __typeof__(g()) z = 0;
  return r + z + (int)sizeof(int[2]);
}
