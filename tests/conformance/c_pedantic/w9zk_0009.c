#pragma clang diagnostic error "-Wpedantic"
enum e { A }; int x __attribute__((aligned(sizeof(enum e *))));
