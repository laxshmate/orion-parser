#pragma clang diagnostic error "-Wreturn-type"
struct S { int a; };
struct S g(int x) { x++; }
