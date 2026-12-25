#pragma clang diagnostic error "-Wzero-length-array"
int x __attribute__((aligned(sizeof(int[0]) + 8)));
