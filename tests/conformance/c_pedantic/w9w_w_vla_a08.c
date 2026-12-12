#pragma clang diagnostic error "-Wvla"
void f(int n) { (void)sizeof(int[n]); }
