void h(int n) { __asm__("" : [a] "=m"(n) : "[a]"(n + 1)); }
