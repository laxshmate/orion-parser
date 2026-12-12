#pragma clang diagnostic error "-Wzero-length-array"
unsigned long a = __builtin_offsetof(struct { int x; }, x);
