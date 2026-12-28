void h(int n) { __asm__("" : "+m"(n), "=r"(n) : "1"(n + 1), "0"(n)); }
