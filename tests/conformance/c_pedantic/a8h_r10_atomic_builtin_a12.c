int a;
void f(void) { __atomic_store_n(&a, (int *)0, 0); }
