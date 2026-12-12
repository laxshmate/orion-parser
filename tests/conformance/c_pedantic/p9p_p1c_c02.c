#pragma GCC diagnostic warning "-Wpedantic"
int f(void *p) { return *(char *)(p + 1); }
