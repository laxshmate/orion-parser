struct k { int n[4]; int m; struct { int q[2]; } r; }; int a = __builtin_offsetof(struct k, n[1.5]);
