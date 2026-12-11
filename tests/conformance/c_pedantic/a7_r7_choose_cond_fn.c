int x;
int f(void) { return __builtin_choose_expr(x, 1, 2); }
