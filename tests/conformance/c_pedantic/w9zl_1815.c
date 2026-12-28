#pragma clang diagnostic error "-Wpedantic"
enum t { A0 = 8 }; typedef int t; int f(x, y) union t x, (*y)[2]; { return 0; }
