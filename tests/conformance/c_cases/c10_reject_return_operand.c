/* rejected (clang too): asm in an expression */
int f(void) { return __asm__("x") 1; }
