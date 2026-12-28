#pragma clang diagnostic error "-Wpedantic"
int f(x, y) union t x; const union t *y; { return sizeof(enum t); }
