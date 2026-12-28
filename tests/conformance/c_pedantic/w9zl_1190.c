struct b { int m, k; }; int x __attribute__((aligned(_Generic(1, b: 8, default: 4))));
