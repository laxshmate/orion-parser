int y, *ip; void h(void) { __builtin_choose_expr(y, _Generic(*ip, float: 1), 1); }
