struct s { int m; } sv; float fl; int y; int k = _Generic(y, union s { int a; } *: 1, union s *: 2, default: 4);
