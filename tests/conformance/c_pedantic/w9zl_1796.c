#pragma clang diagnostic ignored "-Wgnu"
extern struct t *gp; void f(union t *x, int y __attribute__((aligned(sizeof(union t)))));
