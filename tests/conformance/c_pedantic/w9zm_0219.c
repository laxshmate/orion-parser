typedef int R[2]; typedef R A[]; A x = { 1, 2, 3 }; int kk[sizeof x == 16 ? 1 : -1]; int k = sizeof x[0];
