#pragma clang diagnostic error "-Wzero-length-array"
void f(void) { void *p = &&l; l: (void)p; }
