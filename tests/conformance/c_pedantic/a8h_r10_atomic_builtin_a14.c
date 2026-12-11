long a;
void f(void) { int t = 0; __atomic_store(&a, &t, 0); }
