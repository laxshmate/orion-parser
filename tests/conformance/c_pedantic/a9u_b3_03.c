void f(void) {
  int a[({ 2; })];
  (void)a;
}
