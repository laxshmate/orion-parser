extern int g[]; void h(void) { __asm__("" : : "g"(g)); }
