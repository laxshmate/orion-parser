struct s { int m; } sv; float fl; int y; void h(void) { int k = _Generic(y, union s { int a; } *: 1, union s [2]: 2, default: 4); }
