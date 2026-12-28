#pragma GCC diagnostic ignored "-Wpedantic"
typedef enum t { A0 = 8 } t; int f(int x __attribute__((aligned(_Alignof(union t *))))), g(struct t (*y)[2]);
