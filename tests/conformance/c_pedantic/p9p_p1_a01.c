#pragma GCC diagnostic error "-Wpointer-arith"
int f(void *p) { return *(char *)(p + 1); }
