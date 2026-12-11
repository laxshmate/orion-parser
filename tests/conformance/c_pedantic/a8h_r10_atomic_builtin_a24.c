int a;
int f(void) { int v = 1, r; __atomic_exchange(&a, &v, &r, 0); return __atomic_exchange_n(&a, 2, 0); }
