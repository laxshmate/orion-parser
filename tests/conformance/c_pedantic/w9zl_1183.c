struct b { int m, k; }; int f(int x __attribute__((aligned(_Generic((b)8, b: 8, default: 4)))));
