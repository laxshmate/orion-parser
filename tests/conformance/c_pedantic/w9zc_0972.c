struct k { int n[4]; int m; }; int *x; void h(void) { __builtin_offsetof(struct k, n[x]); }
