#pragma clang diagnostic error "-Wvla"
void f(int n) { int a[3][n]; (void)a; }
