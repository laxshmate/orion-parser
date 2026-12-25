#pragma clang diagnostic ignored "-Wgnu"
int x __attribute__((aligned(sizeof(int[1 ?: 2]))));
