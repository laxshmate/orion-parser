#pragma clang diagnostic ignored "-Wgnu"
typedef struct t { int b; } t; void f(union t (*x)[2], enum t { A } y);
