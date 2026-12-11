_Atomic float a;
void f(void) { __c11_atomic_fetch_and(&a, 1, 0); }
