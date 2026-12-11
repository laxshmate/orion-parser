_Alignas(16) int g[4];
enum { A1 = __builtin_assume_aligned(g, 16) == (void *)g };
