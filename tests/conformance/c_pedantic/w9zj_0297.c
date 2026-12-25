int n; int g(int); int a __attribute__((aligned(__builtin_choose_expr(g(1), 2, 3)))) = u;
