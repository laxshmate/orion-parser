void f(void) { struct s { int a; } x; if (1) { struct s; struct s *p; p->a; } }
