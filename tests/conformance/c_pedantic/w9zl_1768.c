#pragma GCC diagnostic ignored "-Wpedantic"
enum t { A0 = 8 }; typedef int t; struct z { int a; } __attribute__((section("struct t"), aligned(sizeof(union t))));
