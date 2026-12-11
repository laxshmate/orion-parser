int *a;
void f(void) { __sync_lock_release(&a); __sync_swap(&a, 0); }
