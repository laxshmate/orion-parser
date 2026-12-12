#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { for (; p ? ({ return 1; 0; }) : 0; ) { } }
