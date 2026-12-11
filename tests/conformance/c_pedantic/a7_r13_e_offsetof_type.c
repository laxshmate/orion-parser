enum { A = sizeof((char[]){ { "x" } }), B = __builtin_offsetof(struct { int a; }, a) };
