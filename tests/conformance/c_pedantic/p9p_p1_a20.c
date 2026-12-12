#pragma GCC diagnostic error "-Wshift-count-negative"
int g(int x) { return x >> -1; }
