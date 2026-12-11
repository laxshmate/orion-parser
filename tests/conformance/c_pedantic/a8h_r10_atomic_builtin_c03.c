const _Atomic int a;
void f(void) { __c11_atomic_store(&a, 1, 0); }
