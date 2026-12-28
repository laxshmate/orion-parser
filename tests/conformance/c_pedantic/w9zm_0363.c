struct s { int a; } s; struct s f(void); void h(void) { (int)f().a = 1; (int)s.a = 1; }
