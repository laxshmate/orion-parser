void f(int p) {
  enum { A = __builtin_choose_expr(0, 1, p) };
}
