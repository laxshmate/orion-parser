#pragma clang diagnostic error "-Wpedantic"
int t; struct z { int a; } __attribute__((nonnull(_Alignof(enum t))));
