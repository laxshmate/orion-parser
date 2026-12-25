#pragma clang diagnostic ignored "-Wgnu-label-as-value"
int f(int n) { goto *&&L; L: return n; }
