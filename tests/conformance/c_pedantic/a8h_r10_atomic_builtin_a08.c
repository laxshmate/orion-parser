_Atomic int a;
void f(void) { int t; __atomic_load(&a, &t, 0); }
