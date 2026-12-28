void h(int n) { __asm__("" : [a] "=r"(n) : "[a]"(n + 1)); }
