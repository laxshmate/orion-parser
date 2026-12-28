#pragma GCC diagnostic warning "-Wgnu-alignof-expression"
typedef struct a { int m, k; } a; void *x(int) __attribute__((alloc_align(8 - 7 + 0 * (_Generic((struct a *)8, struct a *: 8, default: 4)))));
