int i; void f(void) { __asm__ goto("" : : "r"(u) : : n); goto n; }
