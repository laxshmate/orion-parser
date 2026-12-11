struct S { int a, b, c; } s;
enum { X = &s.c - &s.a };
