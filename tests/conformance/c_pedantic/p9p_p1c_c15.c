#pragma clang diagnostic error "-Wdivision-by-zero"
void abort(void);
int g(int x) { abort(); return x / 0; }
