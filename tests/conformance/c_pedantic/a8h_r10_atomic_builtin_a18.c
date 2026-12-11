int *a;
void f(void) { __atomic_fetch_max(&a, 1, 0); }
