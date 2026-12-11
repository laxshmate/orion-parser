enum { H1 = __builtin_choose_expr(1, 5, 6), H2 = __builtin_choose_expr(0, 5, 6), H3 = __builtin_choose_expr(sizeof(int) == 4, 11, 22) };
