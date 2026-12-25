int i; void h(void) { __asm__("" : "=r"(i) : "0"(5)); __asm__("" : "=r"(i) : "0"(5ll)); }
