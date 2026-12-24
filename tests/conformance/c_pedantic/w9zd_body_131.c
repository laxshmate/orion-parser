void f(void) { struct s { int a; } x; if (sizeof(struct s { char b; })) { struct s y; y.b = 1; } struct s z; z.a = 1; }
