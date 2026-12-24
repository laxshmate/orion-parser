enum { N = 4 }; struct z { int a __attribute__((aligned(N))); } __attribute__((aligned(N * 2), packed)); struct z q[N];
