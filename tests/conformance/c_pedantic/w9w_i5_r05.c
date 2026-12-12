#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { switch (p ? ({ return 1; 0; }) : 0) { } }
