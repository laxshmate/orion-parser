#pragma clang diagnostic error "-Wshift-count-overflow"
int g(char x) { return x << 31; }
