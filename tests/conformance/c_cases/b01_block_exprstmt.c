int x; int a[3]; int *p;
int f(void); int g(void);
void t1(void) {
  x;
  f();
  a[1];
  x = 1;
  *p = 0;
  (f)();
  g(), f();
  a[sizeof(g())];
  x = f();
}
void t2(void) {
  if (x) f(); else g();
  x, f();
  (*p) = g();
}
