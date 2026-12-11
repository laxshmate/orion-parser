int g;
enum { A1 = __builtin_addressof(g) == &g };
