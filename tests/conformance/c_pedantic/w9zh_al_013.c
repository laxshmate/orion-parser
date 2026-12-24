typedef float V __attribute__((vector_size(sizeof(float) * 4))); V a = { 1, 2, 3, 4 }; int k[sizeof(V) == 16 ? 1 : -1];
