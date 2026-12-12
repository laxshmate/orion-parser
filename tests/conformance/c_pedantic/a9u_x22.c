int c(void);
void f(int p) {
  enum { A = __builtin_choose_expr(1, c(), 0) };
}
