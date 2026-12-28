#pragma clang diagnostic ignored "-Wgnu-alignof-expression"
struct { int j; } __attribute__((aligned((struct qa *)8))) x;
