struct s { int m; } sv; int h(int n) { _Generic(1, int: (sv 1)) + sv; }
