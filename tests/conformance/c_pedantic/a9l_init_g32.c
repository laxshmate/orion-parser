struct P { int x, y; };
struct Q { union { int i; float f; } u; struct P p; };
struct Q q = { { 1, 2 }, (struct P){ .z = 3 } };
