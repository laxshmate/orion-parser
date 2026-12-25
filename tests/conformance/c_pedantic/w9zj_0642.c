typedef int V __attribute__((vector_size(16))); V a = { 1, 2, 3, 4 }; V b[2]; int f(V x) { return x[0]; }
