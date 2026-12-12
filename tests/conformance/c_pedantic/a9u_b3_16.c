void f(void) {
  static int a[({ 2; })] = { 1, 2 };
}
