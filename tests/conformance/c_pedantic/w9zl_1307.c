struct s { int a; } sv; int k __attribute__((aligned(_Generic(sv, int [2][] __attribute__((aligned(4))): 1, default: 2))));
