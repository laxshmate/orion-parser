typedef int A[]; A x = { 1, 2, 3 }; int kk[sizeof x == 12 ? 1 : -1]; 
