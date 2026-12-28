struct k { int m; int n[4]; }; const int y = 1; enum { A = __builtin_offsetof(struct k, n[y]) };
