enum t { A0 = 8 }; typedef int t; int f(x, y, z) union t *x; int y __attribute__((aligned(sizeof(struct t)))); struct t **z; { return 0; }
