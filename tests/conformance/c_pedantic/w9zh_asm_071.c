struct s { int a; } s; int t; void h(void) { __asm__("" : "=r"(t) : "0"(s)); }
