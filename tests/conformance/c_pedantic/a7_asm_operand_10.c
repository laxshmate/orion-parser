struct S { int bits : 3; } s; void f(void){ __asm__("" : : "m"(s.bits)); }
