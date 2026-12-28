#pragma clang diagnostic error "-Wpedantic"
union t { int c; long d; }; int f(x, y) union t *x; int y __attribute__((aligned(_Alignof(enum t *)))); { return sizeof(union t); }
