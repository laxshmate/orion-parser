/* rejected (clang too): a wide string literal in asm */
void f(void) { __asm__(L"nop"); }
