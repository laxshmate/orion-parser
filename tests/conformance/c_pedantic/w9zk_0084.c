#pragma clang diagnostic ignored "-Wgnu"
void f(void) { int x __attribute__((aligned(({ 8; })))); }
