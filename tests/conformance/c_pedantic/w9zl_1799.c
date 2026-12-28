#pragma GCC diagnostic ignored "-Wpedantic"
typedef enum t { A0 = 8 } t; struct z { int a; } __attribute__((aligned(_Alignof(enum t))));
