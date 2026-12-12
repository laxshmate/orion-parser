#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { if (p ? ({ return 1; 0; }) : 0) { } }
