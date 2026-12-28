#pragma clang diagnostic ignored "-Wgnu"
union t; typedef struct u { int q; } t; void h(void) { int x __attribute__((aligned(sizeof(struct t)))); }
