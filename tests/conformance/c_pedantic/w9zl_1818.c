enum u { U0 = 4 }; struct t { enum u e; }; int f(x, y, z) union t *x; int y __attribute__((aligned(_Alignof(union t *)))); union t (*z)[2]; { return 0; }
