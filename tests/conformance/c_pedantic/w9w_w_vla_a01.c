#pragma clang diagnostic error "-Wvla"
void f(int n) { int a[n]; (void)a; }
