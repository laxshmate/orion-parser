#pragma clang diagnostic error "-Wdivision-by-zero"
int g(int x) { if (0) { return x / 0; } return x; }
