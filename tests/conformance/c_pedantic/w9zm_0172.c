__typeof__(int[]) x = { [3] = 1 }; int kk[sizeof x == 16 ? 1 : -1]; int k = sizeof x;
