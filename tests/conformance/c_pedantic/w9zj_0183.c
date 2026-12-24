int i; void f(void) { __asm__ goto("%l5" : : "r"(i) : : n); n: ; }
