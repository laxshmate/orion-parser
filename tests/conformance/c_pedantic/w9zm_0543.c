struct k { int m; int n[4]; }; int y; enum { A = __builtin_offsetof(struct k, n[(int)1.5]) };
