void f(void) {
  static char a[sizeof(int[({ 2; })])];
}
