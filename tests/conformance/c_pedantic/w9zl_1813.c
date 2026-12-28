#pragma clang diagnostic ignored "-Wgnu"
enum t { A0 = 8 }; typedef int t; struct z { int a; } __attribute__((alloc_size(_Generic((char)0, char: 8, enum t: 4, struct t *: 2))));
