#pragma clang diagnostic error "-Wc23-extensions"
unsigned long a = __builtin_offsetof(struct { int x; }, x);
