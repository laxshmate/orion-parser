int x;
enum { X = __builtin_choose_expr(x, 1, 2) };
