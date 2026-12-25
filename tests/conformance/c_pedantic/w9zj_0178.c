int i; void f(void) { __asm__ goto("" : : "r"(i) : : n); int x[-1]; }
