struct s { int m; } sv; float fl; int y; int k = _Generic(y, union s [fl]: 1);
