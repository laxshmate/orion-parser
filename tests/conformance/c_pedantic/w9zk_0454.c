#pragma clang diagnostic ignored "-Wpedantic"
int f(int n) { goto *&&L; L: return n; }
