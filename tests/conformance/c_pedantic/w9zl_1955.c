#pragma GCC diagnostic ignored "-Wpedantic"
struct t { int b; }; int x __attribute__((assume_aligned(_Generic("enum t { A }", char *: 8))));
