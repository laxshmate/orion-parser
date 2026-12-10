/* rejected (clang too, every target): a matching constraint out of range */
void f(int x) { __asm__("" : "=r"(x) : "1"(x)); }
