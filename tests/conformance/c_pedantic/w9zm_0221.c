typedef int A[]; void h(void) { static const A x = { 1, 2, 3 }; int kk[sizeof x == 12 ? 1 : -1]; __typeof__(x) z = { 1, 2, 3 }; }
