struct s { int a; } s, t; void h(void) { __asm__("" : "=r"(s) : "0"(t)); }
