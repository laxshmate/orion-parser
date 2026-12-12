#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { while (p ? ({ return 1; 0; }) : 0) { } }
