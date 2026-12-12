#pragma clang diagnostic error "-Wc23-extensions"
void f(void) { void *p = &&l; l: (void)p; }
