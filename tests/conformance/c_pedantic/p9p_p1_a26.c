#pragma GCC diagnostic error "-Wgnu"
int f(void *p) { return *(char *)(p + 1); }
