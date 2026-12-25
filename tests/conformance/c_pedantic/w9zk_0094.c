#pragma clang diagnostic error "-Wgnu-zero-length-array"
int x __attribute__((aligned(sizeof(int[0]) + 8)));
