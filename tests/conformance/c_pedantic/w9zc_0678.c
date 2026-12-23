int x, *p; struct s { int a; } s; void h(void) { l: goto *s; &&l; }
