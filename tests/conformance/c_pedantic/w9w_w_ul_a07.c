#pragma clang diagnostic error "-Wunused-label"
void f(void) { void *p = &&L; L: ; (void)p; }
