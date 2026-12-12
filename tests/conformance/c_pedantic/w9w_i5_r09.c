#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { do { } while (p ? ({ return 1; 0; }) : ({ return 2; 0; })); }
