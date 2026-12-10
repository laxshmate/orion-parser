/* rejected (clang too): an asm output that is no lvalue */
void f(int a, int c) { __asm__("" : "=r"(c ? a : c)); }
