#pragma clang diagnostic error "-Wreturn-type"
int f(int p) { do { } while (({ return 1; 0; })); }
