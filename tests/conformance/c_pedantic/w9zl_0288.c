struct b { int w : 3; } v; void h(void) { __asm__("" : : "im"(v.w)); }
