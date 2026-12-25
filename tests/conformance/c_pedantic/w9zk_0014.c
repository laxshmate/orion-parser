enum e { A = 8 }; int x __attribute__((aligned(__builtin_choose_expr(1, (enum e)8, 0))));
