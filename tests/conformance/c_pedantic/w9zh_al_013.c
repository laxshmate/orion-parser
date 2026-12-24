enum { N = 16 }; typedef float V __attribute__((vector_size(N))); int k[sizeof(V)];
