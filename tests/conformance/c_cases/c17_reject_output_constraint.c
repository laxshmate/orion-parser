/* rejected (clang too): an output constraint without = or + */
void f(int a) { __asm__("" : "r"(a)); }
