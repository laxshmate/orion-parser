#pragma clang diagnostic error "-Wbitfield-constant-conversion"
#pragma clang diagnostic ignored "-Wbitfield-constant-conversion"
struct S { int b : 2; } s = { 7 };
