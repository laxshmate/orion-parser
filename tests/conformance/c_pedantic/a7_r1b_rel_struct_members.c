struct S { int a; int b; } s;
enum { X = &s.b > &s.a };
