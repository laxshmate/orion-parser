#pragma clang diagnostic error "-Wpedantic"
struct t { int b; }; int (*f)(int x[_Generic((enum t *)0, default: 2)], struct t { enum u { B } d; } (*y)[2]);
