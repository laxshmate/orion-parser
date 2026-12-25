#pragma clang diagnostic error "-Wpedantic"
int g; int x __attribute__((aligned(_Alignof(g))));
