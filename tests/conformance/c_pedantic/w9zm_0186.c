__typeof__(int[]) x = { 1, 2 }; __typeof__(x[0]) z[sizeof x / sizeof *x == 2 ? 1 : -1];
