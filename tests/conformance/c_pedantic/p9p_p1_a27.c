#pragma GCC diagnostic push
#pragma GCC diagnostic error "-Wpointer-arith"
int f(void *p) { return *(char *)(p + 1); }
#pragma GCC diagnostic pop
