struct s { int x; }; int f(a) struct s a; { return a.x; } int g(void) { return f(1); }
