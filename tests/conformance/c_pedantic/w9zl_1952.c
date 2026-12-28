#pragma clang diagnostic error "-Wpedantic"
enum t { A0 = 8 }; typedef int t; __attribute__((alloc_align(_Generic('"', int: 8) + 0 * sizeof("struct t")))) int x;
