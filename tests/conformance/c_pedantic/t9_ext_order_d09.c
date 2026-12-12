int t(int p) { return p ?: __builtin_choose_expr(1, ({ 0; }), 1); }
