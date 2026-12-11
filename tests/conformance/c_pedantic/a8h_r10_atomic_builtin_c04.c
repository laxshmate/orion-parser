const _Atomic int a;
int f(void) { return __c11_atomic_load(&a, 0); }
