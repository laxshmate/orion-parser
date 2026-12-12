#pragma clang diagnostic error "-Wunused-variable"
void f(void) { int x; int y = sizeof(x); (void)y; }
