enum { N = 8 }; const int K = 8; struct z { __attribute__((vector_size(N))) struct { int a; } x() __attribute__((aligned(K))) 5; } ;
