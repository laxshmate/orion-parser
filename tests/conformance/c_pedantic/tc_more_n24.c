union U { int a; struct { int x, y; } s; }; union U u = { .s.x = 1, .a = 2 };
