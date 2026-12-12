void f(int p) {
  enum { A = ({ if (__builtin_choose_expr(0, 1, (p))) ; 3; }) };
}
