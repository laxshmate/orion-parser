#pragma clang diagnostic ignored "-Wgnu"
enum t { A0 = 8 }; void h(void) { int x __attribute__((nonnull(sizeof(t)))); }
