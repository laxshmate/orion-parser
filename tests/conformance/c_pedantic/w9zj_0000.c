struct s { int m; } i; void f(void) { __asm__ goto("" : : "r"(i.m) : : n); }
