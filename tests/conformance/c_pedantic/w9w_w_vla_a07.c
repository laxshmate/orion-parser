#pragma clang diagnostic error "-Wvla"
void f(int n) { typedef int T[n]; }
