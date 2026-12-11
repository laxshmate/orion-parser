int x;
enum { H1 = __builtin_choose_expr(1, 5, x) };
