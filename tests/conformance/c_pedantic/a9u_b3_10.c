void f(void) {
  static int a[({ int t = 2; t; })];
}
