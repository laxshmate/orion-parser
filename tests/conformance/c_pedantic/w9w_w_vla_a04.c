#pragma clang diagnostic error "-Wvla"
void f(int n) { int (*p)[n]; (void)p; }
