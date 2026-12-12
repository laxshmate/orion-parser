void f(void) {
  static int a[1 ? ({ 2; }) : 3];
}
