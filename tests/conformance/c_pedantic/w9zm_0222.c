typedef int A[]; int k = sizeof((A){ 1, 2 }); int kk[sizeof((A){ 1, 2 }) == 8 ? 1 : -1];
