#pragma clang diagnostic error "-Wreturn-type"
void abort(void);
int g(int x) { if (x) return 1; abort(); }
