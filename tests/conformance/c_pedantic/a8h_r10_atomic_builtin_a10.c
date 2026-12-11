const int a;
void f(void) { __atomic_store_n(&a, 1, 0); }
