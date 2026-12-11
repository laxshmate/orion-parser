long double a;
void f(void) { __atomic_fetch_add(&a, 1, 0); }
