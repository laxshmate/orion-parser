typedef float V __attribute__((ext_vector_type(4))); V v; _Complex double cd; struct s { int m; } sv; int k = sizeof(int (*)(_Alignas(8) int () __attribute__((vector_size(3)))));
