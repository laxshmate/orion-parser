#pragma clang diagnostic error "-Wreturn-type"
int g(int x) { switch (x) { case 1: return 1; default: return 2; } }
