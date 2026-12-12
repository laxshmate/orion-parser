#pragma clang diagnostic error "-Wshift-count-overflow"
int g(int x) { x <<= 32; return x; }
