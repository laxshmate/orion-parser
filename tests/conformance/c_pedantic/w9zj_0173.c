int i; void f(void) { __asm__ goto("" : : "@"(i) : : n); }
