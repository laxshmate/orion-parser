#pragma clang diagnostic ignored "-Wgnu"
typedef enum t { A0 = 8 } t; void h(void) { int f(int x[(sizeof(enum t)) + 1], t *y); }
