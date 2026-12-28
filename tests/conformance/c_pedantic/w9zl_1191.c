struct b { int m, k; }; int x __attribute__((aligned(_Generic((u)8, int: 8, default: 4))));
