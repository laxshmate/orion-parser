#pragma GCC diagnostic error "-Wpedantic"
int f(void *p) { return *(char *)(p + 1); }
