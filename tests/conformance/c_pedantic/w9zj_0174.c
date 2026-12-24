int i; void f(void) { __asm__ goto("%5" : : "r"(i) : : n); }
