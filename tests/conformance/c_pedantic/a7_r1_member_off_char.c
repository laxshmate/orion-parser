struct S { int a, b, c; } s;
enum { X = (char*)&s.c - (char*)&s.a };
