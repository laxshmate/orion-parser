/* rejected (clang too): asm label on a function definition */
int f(void) __asm__("g") { return 0; }
