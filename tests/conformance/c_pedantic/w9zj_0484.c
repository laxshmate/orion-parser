const int K = 8; struct z { int x __attribute__((aligned(K), vector_size(K))); } ;
