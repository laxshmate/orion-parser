struct s { int a; }; int g(struct s a); int f(void) { return g((void)0); }
