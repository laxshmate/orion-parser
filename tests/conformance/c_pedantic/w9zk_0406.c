#pragma clang diagnostic ignored "-Wgnu"
int g; int x __attribute__((aligned(_Alignof(g))));
