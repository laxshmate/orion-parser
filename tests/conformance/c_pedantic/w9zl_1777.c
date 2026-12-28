#pragma clang diagnostic error "-Wpedantic"
struct t { int b; }; void h(void) { int x __attribute__((vector_size(sizeof(t)))); }
