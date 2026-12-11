int x;
enum { H1 = 2 + __builtin_choose_expr(1, x, 2) };
