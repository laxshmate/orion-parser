enum ee { A = 8, B = __builtin_offsetof(struct { int a; enum ee b; }, b) };
