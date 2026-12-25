#pragma clang diagnostic ignored "-Wpedantic"
int x __attribute__((aligned(sizeof(enum q *))));
