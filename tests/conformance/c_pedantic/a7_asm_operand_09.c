struct S { int bits : 3; } s; void f(void){ __asm__("" : "=r"(s.bits)); }
