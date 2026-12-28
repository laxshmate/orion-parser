#pragma GCC diagnostic ignored "-Wpedantic"
enum t { A0 = 8 }; int (*f)(int x[sizeof(enum t *)], t *y);
