#pragma GCC diagnostic error "-Wpointer-arith"
#pragma GCC diagnostic error "-Wno-pointer-arith"
int f(void *p) { return *(char *)(p + 1); }
