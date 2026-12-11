int x;
enum { H1 = __builtin_choose_expr(0, 5, x) };
