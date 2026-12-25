#pragma clang diagnostic error "-Wpedantic"
int x __attribute__((aligned(sizeof(int[0]) + 8)));
