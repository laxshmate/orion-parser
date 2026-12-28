#pragma GCC diagnostic ignored "-Wpedantic"
enum t { A0 = 8 }; struct z { int (*f)(struct t (*x)[2], int y[_Generic((struct t *)0, default: 2)]); };
