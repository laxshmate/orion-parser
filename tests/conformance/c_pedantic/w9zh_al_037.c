typedef long long ll; struct z { int a; } __attribute__((aligned(sizeof(ll)))); int k[sizeof(struct z) == 8 ? 1 : -1];
