const int k = 1;
enum { X = __builtin_choose_expr(k, 1, 2) };
