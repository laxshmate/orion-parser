/* rejected (clang too, every target): "&" in an input constraint */
void f(int x) { __asm__("" : "=r"(x) : "&r"(x)); }
