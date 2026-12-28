#pragma clang diagnostic error "-Wpedantic"
enum t { A0 = 8 }; typedef int t; int f(x, y) enum t { A } *x; int y __attribute__((alloc_size(_Generic("struct t", char *: 8)))); { return 0; }
