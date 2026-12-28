#pragma clang diagnostic ignored "-Wgnu"
enum t { A0 = 8 }; int f(int x __attribute__((aligned(_Generic("union t {", char *: 8)))));
