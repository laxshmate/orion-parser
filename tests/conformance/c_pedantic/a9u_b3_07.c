void f(void) {
  static int (*p)[({ 2; })];
}
