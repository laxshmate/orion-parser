int a[3]; void h(void) { __asm__("" : "=m"(a) : "m"(a)); __asm__("" : "=r"(a)); }
