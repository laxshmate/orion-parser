#pragma clang diagnostic ignored "-Wgnu"
struct t { int b; }; int x __attribute__((vector_size(sizeof(enum t const *))));
