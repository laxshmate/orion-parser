#pragma clang diagnostic error "-Wshift-count-overflow"
long g(long x) { return x << 40; }
