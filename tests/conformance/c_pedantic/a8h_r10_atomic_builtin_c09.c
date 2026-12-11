_Atomic int a;
void f(void) { __c11_atomic_init(&a, 1); __c11_atomic_init(&a, (int *)0); }
