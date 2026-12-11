_Atomic int a;
int f(void) { return __sync_fetch_and_add(&a, 1); }
