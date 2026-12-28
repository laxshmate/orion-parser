register int r __asm__("eax"); void h(void) { __asm__("" : : "im"(r)); }
