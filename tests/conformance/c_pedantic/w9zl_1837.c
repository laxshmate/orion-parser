#pragma clang diagnostic error "-Wpedantic"
typedef struct t { int b; } t; int x __attribute__((section("struct t"), aligned(sizeof(enum e2 { E2 }))));
