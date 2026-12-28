#pragma clang diagnostic error "-Wpedantic"
enum t { A0 = 8 }; typedef int t; int x __attribute__((alloc_align(_Generic("enum t", char *: 8, default: 4))));
