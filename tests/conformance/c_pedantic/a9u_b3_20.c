void f(void) {
  static int a[({ 2; })], b[({ 3; })];
}
