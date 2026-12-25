#pragma clang diagnostic ignored "-Wpointer-arith"
int k = sizeof(void); _Alignas(void) int x; int f(void *p) { return *(char *)(p + 1); }
