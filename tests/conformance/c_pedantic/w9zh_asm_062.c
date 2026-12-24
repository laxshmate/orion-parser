int i; long l; void h(void) { __asm__("%[x]" : [x] "=r"(l) : "0"(i)); }
