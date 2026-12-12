void f(void) {
  int x = sizeof(int[({ 2; })]);
  (void)x;
}
