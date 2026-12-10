/* rejected (clang too, every target): a matching constraint naming a "+" output */
void f(int x) { __asm__("" : [v] "+r"(x) : "[v]"(x)); }
