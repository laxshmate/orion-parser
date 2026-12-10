/* rejected (clang too): an operand number out of range in the template */
void f(int a) { __asm__("%5" : "=r"(a)); }
