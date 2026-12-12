#pragma clang diagnostic error "-Weverything"
int f(void *p) { return *(char *)(p + 1); }
