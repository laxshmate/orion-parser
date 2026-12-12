#pragma clang diagnostic error "-Wunused"
void f(void) { asm goto("" : : : : L); L: ; }
