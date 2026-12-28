typedef int A[]; typedef A B; B x = { [4] = 3 }; int kk[sizeof x == 20 ? 1 : -1]; 
