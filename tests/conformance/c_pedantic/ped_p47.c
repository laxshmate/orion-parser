int f(void) { struct { int a; } s = { .a = 1, .a = 2 }; return s.a; }
