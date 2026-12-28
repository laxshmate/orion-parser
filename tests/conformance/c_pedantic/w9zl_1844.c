#pragma GCC diagnostic ignored "-Wpedantic"
union t { int c; long d; }; enum t { A = 8 } x __attribute__((vector_size(sizeof(enum t[2]))));
