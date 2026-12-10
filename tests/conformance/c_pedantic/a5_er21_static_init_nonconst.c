int g(void);
void f(void) {
  static int a = g();
  (void)a;
}
