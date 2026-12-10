/* rejected (clang too): an unknown symbolic operand name in the template */
void f(int a) { __asm__("%[nope]" : [x] "=r"(a)); }
