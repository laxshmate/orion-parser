typedef float V __attribute__((vector_size(sizeof(float) * 4))); int k[sizeof(V)];
