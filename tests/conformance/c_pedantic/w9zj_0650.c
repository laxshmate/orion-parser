int f(int n, int a[n] __attribute__((aligned(8))), int b[sizeof(int[n])]) { return a[0]; }
