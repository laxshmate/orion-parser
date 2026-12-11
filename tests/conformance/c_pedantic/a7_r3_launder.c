int g;
enum { A1 = __builtin_launder(&g) == &g };
