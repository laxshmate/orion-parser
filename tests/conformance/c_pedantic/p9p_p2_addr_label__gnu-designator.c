#pragma clang diagnostic error "-Wgnu-designator"
void f(void) { void *p = &&l; l: (void)p; }
