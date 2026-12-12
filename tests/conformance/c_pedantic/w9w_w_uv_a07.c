#pragma clang diagnostic error "-Wunused-variable"
void f(void) { int x; int *p = &x; (void)p; }
