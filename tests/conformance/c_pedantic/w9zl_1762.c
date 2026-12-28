#pragma clang diagnostic ignored "-Wgnu"
typedef enum t { A0 = 8 } t; int f(void) { union t *p; int x __attribute__((alloc_align((t)8))); return 0; }
