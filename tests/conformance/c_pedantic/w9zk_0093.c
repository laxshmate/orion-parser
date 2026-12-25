#pragma clang diagnostic error "-Wgnu-binary-literal"
int x __attribute__((aligned(sizeof(int[0b10]))));
