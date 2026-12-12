void f(int p) {
  struct B { int a : ({ const int k = 33; k; }); };
}
