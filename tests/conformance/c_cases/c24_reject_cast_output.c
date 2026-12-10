/* rejected (clang too): a cast as an asm output */
void f(long a) { __asm__("" : "=r"((int)a)); }
