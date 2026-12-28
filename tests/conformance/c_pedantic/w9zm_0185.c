__typeof__(int[]) x = { 1 }, z = { 1, 2 }; int kk[sizeof x == 4 && sizeof z == 8 ? 1 : -1];
