void f(void){ int x; __asm__("" : "=r"(__builtin_choose_expr(1, 1, x))); }
