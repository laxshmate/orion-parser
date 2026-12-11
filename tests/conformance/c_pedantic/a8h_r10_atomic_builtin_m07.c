int a[3];
int f(void) { return __atomic_load_n(a, 0); }
