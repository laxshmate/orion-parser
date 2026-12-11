struct S { unsigned f : __builtin_choose_expr(1, 3, 40); unsigned g : __builtin_popcount(3); };
