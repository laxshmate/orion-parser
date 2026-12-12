#pragma clang diagnostic push
#pragma clang diagnostic error "-Wreturn-type"
int g(int x) { x++; }
#pragma clang diagnostic pop
int h(int x) { x++; }
