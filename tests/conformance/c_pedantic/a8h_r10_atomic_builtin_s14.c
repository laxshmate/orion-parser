int a;
int f(void) { return __sync_fetch_and_add(&a, (int *)0); }
