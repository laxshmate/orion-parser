struct b { int w : 3; } v; void h(int n) { __asm__("" : "=r"(n) : "0"(v.w)); }
