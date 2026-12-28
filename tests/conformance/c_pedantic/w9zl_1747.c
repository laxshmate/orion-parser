#pragma clang diagnostic error "-Wpedantic"
struct t; int f(x) int x[sizeof(struct t *)]; { enum t *g; return 0; }
