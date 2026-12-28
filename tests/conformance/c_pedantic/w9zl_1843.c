#pragma GCC diagnostic ignored "-Wpedantic"
struct t { int b; }; enum t { A = 8 } x __attribute__((aligned((t)8)));
