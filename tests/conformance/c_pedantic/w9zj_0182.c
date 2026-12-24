int i; void f(void) { __asm__ goto("%l1" : : "r"(i) : : n); n: ; }
