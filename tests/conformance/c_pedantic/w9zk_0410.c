#pragma clang diagnostic ignored "-Wzero-length-array"
int x __attribute__((aligned(sizeof(int[0]) + 8)));
