struct t { char s[4]; int k; } v = { __builtin_choose_expr(1, "x", 0), 3 };
