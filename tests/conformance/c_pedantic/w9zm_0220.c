typedef int A[]; void h(void) { A x = { 1, 2, 3 }; for (int i = 0; i < sizeof x / sizeof *x; i++) x[i] = 1; int kk[sizeof x == 12 ? 1 : -1]; }
