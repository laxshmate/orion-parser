int i; void f(void) { goto n; __asm__ goto("%5" : : "r"(i) : : f1); f1: ; }
