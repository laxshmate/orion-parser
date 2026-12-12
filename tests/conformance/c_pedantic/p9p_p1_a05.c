#pragma clang diagnostic error "-Wpointer-arith"
#pragma clang diagnostic ignored "-Wpointer-arith"
int f(void *p) { return *(char *)(p + 1); }
