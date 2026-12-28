extern int g[]; void h(int n) { __asm__("" : "=m"(n) : "0"(g)); }
