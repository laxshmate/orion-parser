#pragma GCC diagnostic error "-Wcompare-distinct-pointer-types"
int g(int *a, char *b) { return a == b; }
