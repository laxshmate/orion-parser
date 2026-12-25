#pragma clang diagnostic error "-Wpedantic"
int x __attribute__((aligned(sizeof(enum e *))));
