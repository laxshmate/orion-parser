#pragma GCC diagnostic ignored "-Wgnu-pointer-arith"
int f(void *p) { return *(char *)(p + 1); }
