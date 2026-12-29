struct s { int m; } sv; float fl; int y; int f(union s { int a; } x, int y[(union s *)0 == 0]) { return sizeof(union s [2]); }
