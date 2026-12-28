#pragma clang diagnostic error "-Wpedantic"
typedef enum t { A0 = 8 } t; struct z { int x __attribute__((assume_aligned(__builtin_offsetof(struct t, b) + 8))); };
