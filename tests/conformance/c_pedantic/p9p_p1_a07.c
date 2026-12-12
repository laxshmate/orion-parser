int f(void *p) { return *(char *)(p + 1); }
#pragma GCC diagnostic error "-Wpointer-arith"
int g(void *p) { return *(char *)(p - 1); }
