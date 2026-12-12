void f(int p) {
  enum { A = ({ if (__builtin_choose_expr(1,(p),0)) ;3;}) };
}
