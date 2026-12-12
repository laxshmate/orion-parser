#pragma GCC diagnostic error "-Wshift-count-overflow"
int g(int x) { return x << 40; }
