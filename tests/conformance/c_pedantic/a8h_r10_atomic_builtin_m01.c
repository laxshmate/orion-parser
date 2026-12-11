int a;
void f(void) { __atomic_test_and_set(&a, 0); __atomic_clear(&a, 0); __atomic_thread_fence(0); }
