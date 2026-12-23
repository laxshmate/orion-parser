struct s { int x; }; int f(a) struct s a; { return a.x; } int g(void) { struct s v = {1}; return f(v); }
