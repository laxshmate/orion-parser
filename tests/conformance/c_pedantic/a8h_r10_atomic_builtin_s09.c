int a;
int f(void) { return __sync_val_compare_and_swap(&a, 1, (int *)0); }
