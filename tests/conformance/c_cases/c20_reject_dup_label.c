/* rejected (clang too): the same goto label twice */
void f(void) { __asm__ goto("" : : : : L, L); L:; }
