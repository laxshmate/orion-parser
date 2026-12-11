int sw(int x) {
  switch (x) {
  case __builtin_choose_expr(0, 1, 2): return 1;
  case __builtin_popcount(0xf): return 2;
  case __builtin_choose_expr(1, 2, 9): return 3;
  }
  return 0;
}
