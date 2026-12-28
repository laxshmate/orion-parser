void h(void *p, int n) { __asm__("" : "=m"(n) : "0"(*p)); }
