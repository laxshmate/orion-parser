int f(enum { A = 1 } x, enum { B = A / 0 } y __attribute__((aligned(u))));
