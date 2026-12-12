int g;
struct S { int b : ((struct { int a; }){ g }).a; };
