#pragma GCC diagnostic ignored "-Wpedantic"
extern struct t *gp; int f(int x __attribute__((aligned(_Generic("t", char *: 8, enum t: 4)))));
