enum { N = 8 }; struct z { _Alignas(N) int a; }; int k[sizeof(struct z)];
