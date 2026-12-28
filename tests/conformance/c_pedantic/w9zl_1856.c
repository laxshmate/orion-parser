#pragma clang diagnostic error "-Wpedantic"
int t; struct z { struct t { struct u { int c; } d; } i; int x __attribute__((section("struct t"), aligned(__builtin_offsetof(struct t, b) + 8))); };
