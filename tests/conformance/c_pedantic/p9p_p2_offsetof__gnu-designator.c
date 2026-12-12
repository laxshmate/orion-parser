#pragma clang diagnostic error "-Wgnu-designator"
unsigned long a = __builtin_offsetof(struct { int x; }, x);
