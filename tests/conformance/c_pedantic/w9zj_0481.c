const int K = 8; struct z { int x __attribute__((vector_size(3), aligned(K))); } ;
