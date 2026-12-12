struct P { int x, y; };
struct Q { union { int i; float f; } u; struct P p; };
struct Q q[2] = { { { 1, 2 }, { .z = 3 } }, { { 1, 2 } } };
