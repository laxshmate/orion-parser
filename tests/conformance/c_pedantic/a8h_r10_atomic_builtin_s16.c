long long a;
int f(void) { return __sync_bool_compare_and_swap(&a, 1, 2); }
