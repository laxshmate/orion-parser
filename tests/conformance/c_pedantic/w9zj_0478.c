const int K = 8; struct z { __attribute__((vector_size(8))) struct { int a; } x __attribute__((aligned(K))) 5; } ;
