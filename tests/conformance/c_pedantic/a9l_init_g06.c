struct P { int x, y; };
struct Q { union { int i; float f; } u; struct P p; };
struct Q q = { .u = { 1, 2 }, .p = { .z = 3 } };
