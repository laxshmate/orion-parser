struct s { int w : 3; } sv; __typeof__(__builtin_choose_expr(1, sv.w, 2)) x;
