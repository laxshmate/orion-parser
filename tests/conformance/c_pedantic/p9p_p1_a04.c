#pragma GCC diagnostic push
#pragma GCC diagnostic error "-Wpointer-arith"
#pragma GCC diagnostic pop
int f(void *p) { return *(char *)(p + 1); }
