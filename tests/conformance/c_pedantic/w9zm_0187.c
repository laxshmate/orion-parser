static const __typeof__(int[]) x = { 1, 2 }; int f(void) { return x[1] + sizeof x; }
