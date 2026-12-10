/* rejected (clang too): asm in the init clause of a for */
void f(void) { for (__asm__("nop"); ;) break; }
