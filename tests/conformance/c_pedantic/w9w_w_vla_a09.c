#pragma clang diagnostic error "-Wvla"
void f(int n) { (void)(int (*)[n])0; }
