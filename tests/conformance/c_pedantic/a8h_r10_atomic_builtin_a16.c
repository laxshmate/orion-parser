float a;
void f(void) { __atomic_fetch_and(&a, 1, 0); }
