_Atomic int a;
int f(void) { return __atomic_always_lock_free(sizeof a, &a) + __c11_atomic_is_lock_free(4); }
