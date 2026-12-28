struct q; extern struct q s; void h(void) { __asm__("" : : "im"(s)); }
