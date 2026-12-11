volatile int a;
int f(void) { return __atomic_add_fetch(&a, 1, 5); }
