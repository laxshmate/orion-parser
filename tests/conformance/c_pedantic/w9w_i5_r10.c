#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { for (int i = p ? ({ return 1; 0; }) : 0; ; ) { } }
