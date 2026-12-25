#pragma clang diagnostic error "-Wgnu"
int g; int x __attribute__((aligned(_Alignof(g))));
