_Atomic int a;
int f(void) { return __atomic_load_n(&a, 0); }
