#pragma clang diagnostic error "-Wsingle-bit-bitfield-constant-conversion"
struct S { int b : 2; int one : 1; } s = { 7, 1 };
