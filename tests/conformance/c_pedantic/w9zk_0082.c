#pragma clang diagnostic ignored "-Wgnu-binary-literal"
int x __attribute__((aligned(sizeof(int[0b10]) + (1 ?: 2))));
