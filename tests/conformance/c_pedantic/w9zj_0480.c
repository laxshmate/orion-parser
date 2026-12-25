const int K = 8; __attribute__((vector_size(8))) struct { int a; } x __attribute__((aligned(K))) 5;
