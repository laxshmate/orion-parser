#pragma clang diagnostic ignored "-Wgnu"
struct s { int x __attribute__((aligned(0b1000))); int y; } __attribute__((aligned(0b10000)));
