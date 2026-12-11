_Atomic int a;
_Bool f(void) { long e; return __c11_atomic_compare_exchange_strong(&a, &e, 1, 0, 0); }
