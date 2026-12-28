#pragma clang diagnostic error "-Wpedantic"
typedef struct t { int b; } t; int f(struct t { int a; } *x, int y[(sizeof(enum t)) + 1]);
