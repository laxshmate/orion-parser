/* rejected (clang too): an attribute list before an asm statement */
void f(void) { __attribute__((unused)) __asm__("nop"); }
