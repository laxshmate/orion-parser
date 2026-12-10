struct S { int a; int b; }; union U { int a; char c; }; struct T { int a[2]; };
struct T s5 = { { 1, 2, 3 } };
