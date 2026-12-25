#pragma clang diagnostic ignored "-Wpedantic"
int x __attribute__((aligned(sizeof(int[0]) + 8))); int y 5;
