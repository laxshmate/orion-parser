enum t { A0 = 8 }; int f(x, y) union t *x; int y __attribute__((aligned(sizeof(enum t[2])))); { return 0; }
