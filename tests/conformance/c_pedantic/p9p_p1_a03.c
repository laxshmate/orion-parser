#pragma GCC diagnostic error "-Wgnu-pointer-arith"
int f(void *p) { return *(char *)(p + 1); }
