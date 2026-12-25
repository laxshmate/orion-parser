typedef long long ll; struct z { int a; } __attribute__((aligned((ll)8))); int k[sizeof(struct z) == 8 ? 1 : -1];
