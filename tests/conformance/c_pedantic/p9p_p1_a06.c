#pragma clang diagnostic error "-Wpointer-arith"
#pragma clang diagnostic warning "-Wpointer-arith"
int f(void *p) { return *(char *)(p + 1); }
