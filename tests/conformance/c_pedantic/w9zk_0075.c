#pragma clang diagnostic ignored "-Wpedantic"
int g; int x __attribute__((aligned(_Alignof(g))));
