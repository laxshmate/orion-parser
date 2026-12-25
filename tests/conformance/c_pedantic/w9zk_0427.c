#pragma clang diagnostic ignored "-Wpedantic"
enum e { A = 8 }; int x __attribute__((aligned(sizeof(enum e))));
