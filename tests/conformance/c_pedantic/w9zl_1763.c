#pragma clang diagnostic ignored "-Wgnu"
enum t { A0 = 8 }; typedef int t; struct z { int x __attribute__((unused, aligned(__builtin_offsetof(struct t, b) + 8))); };
