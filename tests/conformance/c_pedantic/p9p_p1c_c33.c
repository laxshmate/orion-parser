#pragma clang diagnostic error "-Wreturn-type"
int g(int x) { goto out; out: return x; }
