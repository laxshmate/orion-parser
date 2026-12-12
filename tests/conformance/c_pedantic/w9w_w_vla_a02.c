#pragma clang diagnostic error "-Wvla"
void f(int n) { int a[n][3]; (void)a; }
