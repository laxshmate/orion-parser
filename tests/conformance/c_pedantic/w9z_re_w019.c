struct s; int f(a) int a; { return a; } int g(struct s *p) { return f(1, *p); }
